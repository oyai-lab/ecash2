import json
import os
import platform
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2 import bls

rows, times = [], {}
R = random.Random(1)

def check(name, ok, detail=""):
    rows.append({"name": name, "pass": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)

def ask(f, *a):

    try:
        return f(*a)
    except bls.BadKey:
        return "refused"

def both(f, *a):
    out = []
    for on in (False, True):
        bls.use_blst(on)
        out.append(ask(f, *a))
    bls.use_blst(False)
    return out

def same(name, want, f, *a):
    x, y = both(f, *a)
    check(name, x == y and (want is None or x == want), f"{x if not isinstance(x, bytes) else 'same bytes'}"
          if x == y else f"today {x}, blst {y}")

m, m2 = b"consume approval", b"another fold"
seats = [bls.keygen() for _ in range(50)]
pks, sigs = [s[1] for s in seats], [bls.sign(s[0], m) for s in seats]
agg = bls.aggregate(sigs)

X0 = "02c2d18e033b960562aae3cab37a27ce00d80ccd5ba4b7fe0e7a210245129dbec7780ccc7954725f4168aff2787776e6"
X1 = "139cddbccdc5e91b9623efd38c49f81a6f83f175e80b06fc374de9eb4b41dfe4ca3a230ed250fbe3a2acf73a41177fd8"
h = bls._hash(b"QUUX-V01-CS02-with-BLS12381G2_XMD:SHA-256_SSWU_RO_", b"abc").to_compressed_bytes()
check("hash to the curve matches the published RFC 9380 vector",
      bytes([h[0] & 0x1f]) + h[1:] == bytes.fromhex(X1 + X0))
same("sign: same bytes", None, bls.sign, seats[0][0], m)
same("proof of possession: same bytes", None, bls.pop_prove, seats[0][0], pks[0])
same("aggregate: same bytes", None, bls.aggregate, sigs)
same("an honest signature holds", True, bls.verify, pks[0], m, sigs[0])
same("another message fails", False, bls.verify, pks[0], m2, sigs[0])
same("another key fails", False, bls.verify, pks[1], m, sigs[0])
same("a proof of possession holds", True, bls.pop_ok, pks[0], seats[0][2])
same("a signature is no proof of possession", False, bls.pop_ok, pks[0], bls.sign(seats[0][0], pks[0]))
same("a proof of possession is no signature", False, bls.verify, pks[0], pks[0], seats[0][2])
same("a quorum of 50 holds", True, bls.fast_aggregate_verify, pks, m, agg)
same("a quorum naming 49 of the 50 fails", False, bls.fast_aggregate_verify, pks[:49], m, agg)
same("a quorum naming one twice fails", False, bls.fast_aggregate_verify, pks + pks[:1], m, agg)
same("no signer at all fails", False, bls.fast_aggregate_verify, [], m, agg)
rk, r = bls.rogue_key(pks[:3])
same("the rogue key forges where no proof is asked", True, bls.fast_aggregate_verify, pks[:3] + [rk], m, bls.sign(r, m))
same("the rogue key has no proof", False, bls.pop_ok, rk, bls.sign(r, b"x"))
neg = bls.ak.Scalar(bls.R - 1) * seats[0][0] if hasattr(bls.ak.Scalar, "__mul__") else None
npk, ns = (bls.G1 * neg).to_compressed_bytes(), bls.sign(neg, m)
same("two keys that cancel: no signature fits them", False, bls.fast_aggregate_verify, [pks[0], npk], m, agg)

idk = [b"\xc0" + bytes(47), b"\xe0" + bytes(47), b"\xc0" + bytes(46) + b"\x01", b"\xff" * 48]
ids = [b"\xc0" + bytes(95), b"\xe0" + bytes(95), b"\xc0" + bytes(94) + b"\x01", b"\xff" * 96]
for i, k in enumerate(idk):
    for j, s in enumerate(ids):
        for f, n in ((bls.pop_ok, "registers"), (bls.verify, "signs")):
            a = (k, s) if f is bls.pop_ok else (k, m, s)
            x, y = both(f, *a)
            if x is not False or y is not False:
                check(f"identity key form {i}, signature form {j}: {n}", False, f"today {x}, blst {y}")
check("no encoding of the identity registers or signs, in 4 by 4 forms", all(r["pass"] for r in rows))
same("a quorum with an identity key fails", False, bls.fast_aggregate_verify, pks + [idk[2]], m, agg)
for j, s in enumerate(ids):
    same(f"aggregate refuses the identity signature, form {j}", "refused", bls.aggregate, sigs[:2] + [s])
bls.REFUSE_IDENTITY = False
bls._pk_cache.clear()
check("with the check off, an identity key registers and signs everything (today's library, before this step)",
      bls.pop_ok(idk[2], ids[2]) and bls.verify(idk[2], m, ids[2]) and bls.fast_aggregate_verify(pks + [idk[2]], m, agg))
bls.REFUSE_IDENTITY = True
bls._pk_cache.clear()

diff, n, held = [], 0, 0
T0 = time.time()
for t in range(3000):
    k, s = bytearray(pks[t % 50]), bytearray(sigs[t % 50])
    kind = t % 6
    b = k if t % 2 else s
    if kind < 2:
        b[R.randrange(len(b))] ^= 1 << R.randrange(8)
    elif kind < 4:
        b[0] ^= R.choice([0x20, 0x40, 0x80, 0x60, 0xa0, 0xe0])
    elif kind == 4:
        b[:] = R.randbytes(len(b))
        b[0] = (b[0] & 0x1f) | R.choice([0x80, 0xa0])
    else:
        b[:] = b[:R.randrange(len(b))] if t % 12 == 5 else b + b"\0" * R.choice([1, 48, 96])
    k, s = bytes(k), bytes(s)
    x, y = both(bls.verify, k, m, s)
    x2, y2 = both(bls.aggregate, [s, sigs[0]])
    n += 1
    held += x is True
    if x != y or x2 != y2:
        diff.append((t, k.hex(), s.hex(), str(x), str(y)))
check("damaged keys and signatures: one answer from both", not diff, f"{n} inputs, {len(diff)} differ, {held} held")

P = 0x1a0111ea397fe69a4b1ba7b6434bacd764774b84f38512bf6730d2a0f6b0f6241eabfffeb153ffffb9feffffffffaaab
low, x = [], 0
while len(low) < 8:
    x += 1
    if pow((x ** 3 + 4) % P, (P - 1) // 2, P) == 1:
        low.append((x | 1 << 383).to_bytes(48, "big"))
check("keys outside the subgroup are refused by both", all(both(bls.pop_ok, k, sigs[0]) == [False, False] and
      both(bls.verify, k, m, sigs[0]) == [False, False] for k in low) and
      all(_bad for _bad in (ask(bls.decode_pk, k) == "refused" for k in low)), f"{len(low)} keys")

def per(f, n):
    t = time.process_time()
    for _ in range(n):
        f()
    return round((time.process_time() - t) / n * 1e3, 3)

for on in (False, True):
    bls.use_blst(on)
    times["blst" if on else "today"] = {
        "sign_ms": per(lambda: bls.sign(seats[0][0], m), 100), "verify_ms": per(lambda: bls.verify(pks[0], m, sigs[0]), 100),
        "quorum_50_ms": per(lambda: bls.fast_aggregate_verify(pks, m, agg), 100),
        "aggregate_50_ms": per(lambda: bls.aggregate(sigs), 20), "proof_of_possession_ms": per(lambda: bls.pop_ok(pks[0], seats[0][2]), 100)}
bls.use_blst(False)
print(json.dumps(times, indent=1))
ok = sum(r["pass"] for r in rows)
out = {"note": "MEASURED, processor time of this process, tests/blsfast_test.py", "cpu": platform.processor() or platform.machine(),
       "passed": ok, "of": len(rows), "times": times, "rows": rows}
json.dump(out, open(os.path.join(HERE, "..", "results", "blsfast_test.json"), "w"), indent=1)
print(f"{ok} of {len(rows)} pass")
sys.exit(ok != len(rows))
