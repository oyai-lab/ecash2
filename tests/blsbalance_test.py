import json
import os
import platform
import random
import sys
import time

from nacl.signing import SigningKey

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import bls, hidden as hd, zk

R = []
SEED = int(os.environ.get("ECASH2_SEED", "0")) or int.from_bytes(os.urandom(4), "big")
rng = random.Random(SEED)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 400

def check(name, ok):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name, flush=True)

def both(f):
    out = []
    for on in (False, True):
        bls.use_blst(on)
        try:
            out.append(("ok", f()))
        except Exception as e:
            out.append(("raise", type(e).__name__))
    bls.use_blst(False)
    return out

def off_group():
    while True:
        b = bytes([0x80 | rng.randrange(0x1a)]) + rng.randbytes(47)
        try:
            zk.ak.G1Point.from_compressed_bytes_unchecked(b)
        except Exception:
            continue
        try:
            zk.pt(b)
        except zk.ZkError:
            return b

def plain_pts(bs):
    try:
        return [zk.pt(b) for b in bs]
    except zk.ZkError:
        return None

def flip(b: bytes) -> bytes:
    i, k = rng.randrange(len(b)), rng.randrange(8)
    return b[:i] + bytes([b[i] ^ (1 << k)]) + b[i + 1:]

def part_decode():
    good = [zk.pt_bytes(zk.G * zk.rand_scalar()) for _ in range(20)] + [zk.IDENTITY]
    bls.use_blst(True)
    fast = zk.pts_fast(good)
    check("decoding: 21 good points, the identity among them, read the same", fast == [zk.pt(b) for b in good])
    bad = {"a point outside the subgroup": off_group(), "the identity in a second form": b"\xc0" + b"\x01" + bytes(46),
           "the identity flag with the sign bit": b"\xe0" + bytes(47), "x not below p": b"\x9f" + b"\xff" * 47,
           "no compression flag": bytes(48), "47 bytes": good[0][:47]}
    for nm, b in bad.items():
        check(f"decoding: {nm} among good ones -> refused by both", zk.pts_fast(good[:3] + [b]) is None and
              plain_pts(good[:3] + [b]) is None)
    diff = 0
    for _ in range(N):
        bs = [flip(b) if rng.random() < 0.3 else b for b in rng.sample(good, 5)]
        p, f = plain_pts(bs), zk.pts_fast(bs)
        diff += p != f
    bls.use_blst(False)
    check(f"decoding: {N} lists with random bit flips read the same by both", diff == 0)

def balance_case():
    k = rng.randrange(1, 4)
    ins_v = [rng.randrange(1, 10 ** 9) for _ in range(k)]
    fee = rng.randrange(0, 1000)
    outs_v = [rng.randrange(0, 10 ** 6) for _ in range(rng.randrange(1, 5))]
    outs_v.append(sum(ins_v) - fee - sum(outs_v))
    ri = [zk.rand_scalar() for _ in ins_v]
    ro = [zk.rand_scalar() for _ in outs_v]
    ins = [zk.G * zk.sc(v) + zk.H * r for v, r in zip(ins_v, ri)]
    outs = [zk.G * (zk.sc(v) if v >= 0 else zk.ZERO - zk.sc(-v)) + zk.H * r for v, r in zip(outs_v, ro)]
    ctx = rng.randbytes(32)
    return ctx, ins, outs, fee, zk.balance_prove(ctx, ins, outs, fee, ri, ro)

def part_balance():
    diff, honest = 0, 0
    for i in range(N):
        ctx, ins, outs, fee, pf = balance_case()
        a = both(lambda: zk.balance_verify(ctx, ins, outs, fee, pf))
        honest += a == [("ok", True), ("ok", True)]
        choice = i % 8
        if choice == 0:
            pf = flip(pf)
        elif choice == 1:
            fee += 1
        elif choice == 2:
            ctx = flip(ctx)
        elif choice == 3:
            pf = pf[:48] + (int.from_bytes(pf[48:], "little") + bls.R).to_bytes(32, "little")
        elif choice == 4:
            pf = off_group() + pf[48:]
        elif choice == 5:
            pf = pf[:-1]
        elif choice == 6:
            outs = outs[:-1]
        else:
            fee = -1
        b = both(lambda: zk.balance_verify(ctx, ins, outs, fee, pf))
        diff += b[0] != b[1] or b[0] == ("ok", True)
    check(f"sum proof: {N} honest proofs taken by both", honest == N)
    check(f"sum proof: {N} damaged ones (8 kinds) refused by both, the same way", diff == 0)
    ctx = b"edge"
    P = zk.G * zk.rand_scalar()
    zero_r = [zk.rand_scalar()]
    pf = zk.balance_prove(ctx, [P + zk.H * zero_r[0]], [P], 0, zero_r, [zk.ZERO])
    check("sum proof: excess the identity-free edge (only blinding left) taken by both",
          both(lambda: zk.balance_verify(ctx, [P + zk.H * zero_r[0]], [P], 0, pf)) == [("ok", True)] * 2)
    pf0 = zk.balance_prove(ctx, [P], [P], 0, [zk.ZERO], [zk.ZERO])
    check("sum proof: excess the identity taken by both", both(lambda: zk.balance_verify(ctx, [P], [P], 0, pf0)) ==
          [("ok", True)] * 2)
    check("sum proof: a fee that is not a number: the same error from both",
          len(set(map(str, both(lambda: zk.balance_verify(ctx, [P], [P], "0", pf0))))) == 1)

class Party:
    def __init__(self):
        self.sk = SigningKey.generate()
        self.vk = bytes(self.sk.verify_key)
        self.acct = hd.h("account-owner", self.vk).hex()

def payments():
    a, b, c = Party(), Party(), Party()
    Z = hd.Opening(0, zk.ZERO)
    g = {"account": a.acct, "beacon": os.urandom(16).hex(), "epoch": 1, "index": 0, "balance_c": hd.ZERO_C,
         "fee_credit_c": hd.ZERO_C, "genesis": True}
    b0, p0, bal0, fc0, _ = hd.make_payment(hd.COIN, g, Z, Z, [], [("wire-1", 5_000_000)], [], compact=True)
    b1, p1, *_ = hd.make_payment(hd.COIN, b0["new_head"], bal0, fc0, [], [], [(b.vk, b.acct, 2_500_000)], compact=True)
    out = b1["outputs"][0]
    _, v, r, _n = (None,) + hd.unseal(bytes(b.sk._signing_key), b.acct, out)
    gb = dict(g, account=b.acct)
    b2, p2, *_ = hd.make_payment(hd.COIN, gb, Z, Z, [("cred-1", out["c"], hd.Opening(v, r))], [("wire-2", 1_000_000)],
                                 [(c.vk, c.acct, 500_000)], compact=True)
    return [(b0, p0), (b1, p1), (b2, p2)]

def hexflip(s: str) -> str:
    i = rng.randrange(len(s))
    return s[:i] + rng.choice([x for x in "0123456789abcdef" if x != s[i]]) + s[i + 1:]

def damage(body, proofs):
    body, proofs = json.loads(json.dumps(body)), json.loads(json.dumps(proofs))
    spots = [(body["new_head"], "balance_c"), (body["new_head"], "fee_credit_c"), (body["old_head"], "fee_credit_c"),
             (body["old_head"], "balance_c"), (proofs, "balance"), (proofs, "rp")] + \
        [(o, "c") for o in body["outputs"]] + [(d, "c") for d in body["folds"] if d["kind"] == "credit"]
    d, k = rng.choice(spots)
    kind = rng.randrange(4)
    if kind == 0:
        d[k] = hexflip(d[k])
    elif kind == 1:
        d[k] = d[k][:-2]
    elif kind == 2:
        d[k] = off_group().hex() if len(d[k]) == 96 else hexflip(d[k])
    else:
        d[k] = "zz" + d[k][2:]
    return body, proofs

def part_check():
    ps = payments()
    for i, (b, p) in enumerate(ps):
        check(f"coin check, payment {i} (opening, pay, fold a credit): taken by both",
              both(lambda: hd.check(b, p, compact=True)) == [("ok", None)] * 2)
    diff, why = 0, {}
    for _ in range(N):
        b, p = rng.choice(ps)
        b, p = damage(b, p)
        r = both(lambda: hd.check(b, p, compact=True))
        diff += r[0] != r[1] or r[0] == ("ok", None)
        why[str(r[1][1])] = why.get(str(r[1][1]), 0) + 1
    check(f"coin check: {N} damaged payments refused by both with the same reason ({why})", diff == 0)
    return ps

def timing(ps):

    b, p = ps[1]
    out = {}
    fs = [o["c"] for o in b["outputs"]] + [b["new_head"]["balance_c"], b["new_head"]["fee_credit_c"],
                                           b["old_head"]["fee_credit_c"], b["old_head"]["balance_c"]]
    raw = [bytes.fromhex(f) for f in fs]
    ctx, ins, outs, fee, pf = balance_case()
    for name, on, lever in (("python", False, False), ("range_only", True, False), ("lever_a", True, True)):
        bls.use_blst(on)
        zk.LEVER_A = lever
        for _ in range(5):
            hd.check(b, p, compact=True)
        reps = 300
        t = time.process_time()
        for _ in range(reps):
            zk.pts_fast(raw) if lever else [zk.pt(x) for x in raw]
        dec = (time.process_time() - t) / reps
        t = time.process_time()
        for _ in range(reps):
            zk.balance_verify(ctx, ins, outs, fee, pf)
        bal = (time.process_time() - t) / reps
        t = time.process_time()
        for _ in range(60):
            hd.check(b, p, compact=True)
        whole = (time.process_time() - t) / 60
        out[name] = {"decode_5_points_ms": round(dec * 1e3, 4), "sum_proof_ms": round(bal * 1e3, 4),
                     "coin_check_alone_ms": round(whole * 1e3, 3)}
    zk.LEVER_A = True
    bls.use_blst(False)
    print(json.dumps(out, indent=1))
    return out

def main():
    bls.lib()
    part_decode()
    part_balance()
    ps = part_check()
    t = timing(ps)
    print(f"{sum(R)} of {len(R)} (seed {SEED})")
    res = {"note": "MEASURED, processor time of this process, tests/blsbalance_test.py; parity checks above",
           "cpu": platform.processor() or platform.machine(), "seed": SEED, "n": N, "passed": sum(R), "of": len(R),
           "timing": t}
    json.dump(res, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results",
                                     "blsbalance_test.json"), "w"), indent=1)
    sys.exit(0 if all(R) else 1)

if __name__ == "__main__":
    main()
