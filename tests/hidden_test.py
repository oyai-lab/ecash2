import functools
import json
import os
import sys
import time

from nacl.signing import SigningKey

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecash2 import hidden as hd, zk

COMPACT = os.environ.get("ECASH2_COMPACT") == "1"
if COMPACT:
    hd.make_payment = functools.partial(hd.make_payment, compact=True)
    hd.check = functools.partial(hd.check, compact=True)
RESULTS = []

def check(name, cond):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name)

def refused(name, body, proofs, why=None):
    r = hd.check(body, proofs)
    check(f"{name} -> refused ({r})", r is not None and (why is None or why in r))

def cannot_prove(name, fn):
    try:
        fn()
        check(f"{name} -> cannot be proved", False)
    except zk.ZkError:
        check(f"{name} -> cannot be proved", True)

class Party:
    def __init__(self, name):
        self.sk = SigningKey.generate()
        self.vk = bytes(self.sk.verify_key)
        self.acct = hd.h("account-owner", self.vk).hex()
        self.name = name

    def sk64(self):
        return bytes(self.sk._signing_key)

def genesis(p: Party):
    return {"account": p.acct, "beacon": os.urandom(16).hex(), "epoch": 1, "index": 0, "balance_c": hd.ZERO_C,
            "fee_credit_c": hd.ZERO_C, "genesis": True}

Z = hd.Opening(0, zk.ZERO)

def compact_cases(coin, alice, bob, carol, h1, bal0, fc0, b1, p1):

    ctx, why = hd.body_digest(b1), "in range"
    pts = hd._points(coin, [hd.pc(o["c"]) for o in b1["outputs"]], None, hd.pc(b1["new_head"]["balance_c"]),
                     hd.pc(b1["new_head"]["fee_credit_c"]), hd.pc(h1["fee_credit_c"]), 10, False)
    names = ["output", "cap", "balance", "fee credit", "fee credit drop", "fee credit use"]
    check("compact: six statements for a coin payment with one output", [b for _, b in pts] == [24, 63, 63, 63, 63, 63])
    check("compact: the proof is over exactly those", hd._holds(ctx + b"compact", pts, p1, "rp"))
    for j, nm in enumerate(names):
        q = list(pts)
        q[j] = (q[j][0] - zk.G * zk.sc(2 ** 62), q[j][1])
        check(f"compact: the {nm} figure moved below zero -> refused", not hd._holds(ctx + b"compact", q, p1, "rp"))
    two = [(bob.vk, bob.acct, 6_000_000), (carol.vk, carol.acct, 6_000_000)]
    big = [("w9", 30_000_000)]
    for nm, flag, kw, pay, w in (("fee credit moved into the balance", "free_fc", {"forge": True, "new_fc_value": 0},
                                  [(bob.vk, bob.acct, 100)], []),
                                 ("the cap split over two outputs", "cap_each", {"cap_each": True}, two, big),
                                 ("an output of nothing", "zero_out", {"zero_out": True}, [(bob.vk, bob.acct, 0)], [])):
        b, p, *_ = hd.make_payment(coin, h1, bal0, fc0, [], w, pay, **kw)
        refused(f"compact, rotten payer: {nm}", b, p, why)
        check(f"compact, rotten payer: {nm}; its own fix off -> taken", hd.check(b, p, **{flag: True}) is None)
        for other in {"free_fc", "cap_each", "zero_out"} - {flag}:
            check(f"compact, rotten payer: {nm}; only {other} off -> refused", hd.check(b, p, **{other: True}) is not None)
        check(f"compact: {nm}; the extra proof has an exact length and is refused at the end",
              hd.exact_why(b, p, compact=True) is None and hd.exact_end(p, False, False) is not None)
        refused(f"compact: {nm}; the weaker proof presented as the full one", b, {**p, "rp": p["alt"]}, why)
    check("compact: an honest payment's lengths are exact", hd.exact_why(b1, p1, compact=True) is None)
    for nm, q in (("a name the rules do not read", {**p1, "junk": "00"}), ("a longer proof", {**p1, "rp": p1["rp"] + "00"}),
                  ("spaces inside", {**p1, "rp": p1["rp"][:2] + "  " + p1["rp"][2:]}), ("a list", {**p1, "rp": [p1["rp"]]})):
        check(f"compact: {nm} -> refused", hd.exact_why(b1, q, compact=True) is not None)
    old_b, old_p, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 100)], compact=False)
    check("the old form passes where it is the form taken", hd.check(old_b, old_p, compact=False) is None)
    refused("the old form where the compact one is taken", old_b, old_p)
    check("the compact form where the old one is taken -> refused", hd.check(b1, p1, compact=False) is not None)
    cb, cp_, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 100)], closing=True)
    check("compact: a closing payment passes and shows its balance shrinks",
          hd.check(cb, cp_) is None and hd.shrink_ok(cb, cp_, True) and hd.exact_why(cb, cp_, compact=True) is None)
    check("compact: no shrink proof, or the main one in its place -> refused",
          not hd.shrink_ok(b1, p1, True) and not hd.shrink_ok(cb, {**cp_, "shrink": cp_["rp"]}, True))
    cannot_prove("compact: a closing payment whose balance does not shrink",
                 lambda: hd.make_payment(coin, h1, bal0, fc0, [], [("w9", 5_000_000)], [(bob.vk, bob.acct, 100)], closing=True))

    for prof in (coin, hd.BANKNOTE):
        for band in prof.bands or (None,):
            check(f"compact: 16 outputs fit, {prof.name} {band or ''}",
                  sum(hd._widths(prof, hd.MAX_OUTPUTS, band, False)) <= hd.cp.MAXN)

def main():
    alice, bob, carol = Party("alice"), Party("bob"), Party("carol")
    coin = hd.COIN
    t = {}

    g = genesis(alice)
    t0 = time.perf_counter()
    b0, p0, bal0, fc0, _ = hd.make_payment(coin, g, Z, Z, [], [("wire-1", 5_000_000)], [])
    t["prove_opening_s"] = time.perf_counter() - t0
    check("opening with a $5 wire passes", hd.check(b0, p0) is None)
    check("opening leaves $3.99999 spendable and $1 fee credit", (bal0.v, fc0.v) == (3_999_990, 1_000_000))

    h1 = b0["new_head"]
    t0 = time.perf_counter()
    b1, p1, bal1, fc1, outs1 = hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 2_500_000)])
    t["prove_coin_s"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    r1 = hd.check(b1, p1)
    t["verify_coin_s"] = time.perf_counter() - t0
    t["coin_proof_bytes"] = hd.proof_size(p1)
    check("coin payment of $2.50 passes", r1 is None)
    check("fee credit paid the toll, balance down by exactly the payment", (bal1.v, fc1.v) ==
          (3_999_990 - 2_500_000, 1_000_000 - 10))

    seen = json.dumps(b1) + json.dumps(p1)
    check("checkers' view does not contain the payee's account", bob.acct not in seen)
    check("checkers' view does not contain the payee's key", bob.vk.hex() not in seen)
    check("checkers' view does not contain the amount as a figure", "2500000" not in seen)
    out = b1["outputs"][0]
    got = hd.unseal(bob.sk64(), bob.acct, out)
    check("bob opens the output sealed to him: $2.50", got is not None and got[0] == 2_500_000)
    check("carol cannot open bob's output", hd.unseal(carol.sk64(), carol.acct, out) is None)
    check("bob's key with carol's account does not match the tag", hd.unseal(bob.sk64(), carol.acct, out) is None)
    check("bob's claim on the credit checks against the tag", hd.claim_ok(out, bob.acct, got[2].hex()))
    check("carol's claim on bob's credit fails", not hd.claim_ok(out, carol.acct, got[2].hex()))

    o = outs1[0]
    check("disclosure with the true opening checks", hd.disclose_ok(out, o.v, o.r.to_le_bytes().hex()))
    check("disclosure of a different amount fails", not hd.disclose_ok(out, o.v + 1, o.r.to_le_bytes().hex()))

    gb = genesis(bob)
    _, v, r, nonce = (None,) + got
    bb, pb, balb, fcb, _ = hd.make_payment(coin, gb, Z, Z, [("cred-1", out["c"], hd.Opening(v, r))],
                                           [("wire-2", 1_000_000)], [(carol.vk, carol.acct, 500_000)])
    check("bob opens with a $1 wire, folds the hidden $2.50 and pays carol $0.50", hd.check(bb, pb) is None)
    check("bob's balance is exactly $1.99999", balb.v == 1_999_990)

    refused("mint: new balance one micro-dollar higher than the figures allow",
            *hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 2_500_000)],
                             new_bal_value=bal1.v + 1)[:2], "does not add up")
    refused("mint: claim a credit at a higher value than its commitment",
            *hd.make_payment(coin, gb, Z, Z, [("cred-1", out["c"], hd.Opening(v + 1_000_000, r))],
                             [("wire-2", 1_000_000)], [])[:2], "does not add up")
    cannot_prove("an output of zero", lambda: hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 0)]))
    cannot_prove("a coin output over $16.78 (the range width)",
                 lambda: hd.make_payment(coin, h1, bal0, fc0, [], [("w9", 30_000_000)],
                                         [(bob.vk, bob.acct, 20_000_000)]))
    cannot_prove("a coin payment over the $10 cap in two outputs",
                 lambda: hd.make_payment(coin, h1, bal0, fc0, [], [("w9", 30_000_000)],
                                         [(bob.vk, bob.acct, 6_000_000), (carol.vk, carol.acct, 6_000_000)]))
    cannot_prove("spending more than the balance holds",
                 lambda: hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 9_000_000)]))
    cannot_prove("fee credit turned into spendable balance",
                 lambda: hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 100)], new_fc_value=0))
    cannot_prove("fee credit grown outside the opening",
                 lambda: hd.make_payment(coin, h1, bal0, fc0, [], [("w9", 5_000_000)], [(bob.vk, bob.acct, 100)],
                                         new_fc_value=2_000_000))
    cannot_prove("opening without the opening fee",
                 lambda: hd.make_payment(coin, genesis(carol), Z, Z, [], [("w8", 5_000_000)], [],
                                         new_fc_value=999_999))

    bad = json.loads(json.dumps(b1))
    C_neg = zk.G * (zk.ZERO - zk.sc(5)) + zk.H * zk.rand_scalar()
    bad["outputs"][0]["c"] = hd.cx(C_neg)
    refused("a negative output with a borrowed proof", bad, p1)

    b6 = json.loads(json.dumps(b1))
    b6["outputs"][0]["tag"] = hd.payee_tag(carol.acct, b"x")
    refused("proofs lifted onto a different body (payee tag swapped)", b6, p1)
    b2 = json.loads(json.dumps(b1))
    b2["new_head"]["epoch"] += 1
    refused("any field changed after proving (epoch)", b2, p1)
    b3 = json.loads(json.dumps(b1))
    b3["fee"] = 0
    refused("toll left unpaid", b3, p1, "toll")
    b4 = json.loads(json.dumps(b1))
    b4["profile"] = "banknote"
    refused("coin proofs presented under the banknote profile", b4, p1)
    b5 = json.loads(json.dumps(bb))
    b5["folds"].append(dict(b5["folds"][0]))
    refused("the same credit folded twice in one payment", b5, pb, "twice")
    g2 = dict(g)
    g2["balance_c"] = hd.cx(zk.commit(5_000_000)[0])
    refused("a genesis head that already holds value", {**b0, "old_head": g2}, p0, "genesis")
    p_missing = dict(p1)
    del p_missing["rp" if COMPACT else "fc_use"]
    refused("a proof left out (fee credit use)", b1, p_missing)
    p_swap = dict(p1)
    if COMPACT:
        p_swap["rp"] = pb["rp"]
        refused("another payment's range proof", b1, p_swap)
        refused("garbage in a proof", b1, {**p1, "rp": "00" * 10})
        refused("garbage of the right length", b1, {**p1, "rp": "00" * (len(p1["rp"]) // 2)})
        compact_cases(coin, alice, bob, carol, h1, bal0, fc0, b1, p1)
    else:
        p_swap["bal"] = p1["fc"]
        refused("two range proofs swapped", b1, p_swap)
        refused("garbage in a proof", b1, {**p1, "cap": "00" * 10})
    refused("garbage commitment", {**b1, "new_head": {**b1["new_head"], "balance_c": "zz"}}, p1)

    bn = hd.BANKNOTE
    gn = genesis(carol)
    bn0, pn0, nbal0, nfc0, _ = hd.make_payment(bn, gn, Z, Z, [], [("wire-3", 900_000_000)], [])
    check("banknote opening with a $900 wire passes", hd.check(bn0, pn0) is None)
    t0 = time.perf_counter()
    bn1, pn1, *_ = hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 600_000_000)])
    t["prove_banknote_s"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    check("banknote payment of $600 passes", hd.check(bn1, pn1) is None)
    t["verify_banknote_s"] = time.perf_counter() - t0
    t["banknote_proof_bytes"] = hd.proof_size(pn1)
    cannot_prove("a coin payment of $600",
                 lambda: hd.make_payment(coin, bn0["new_head"], nbal0, nfc0, [], [],
                                         [(alice.vk, alice.acct, 600_000_000)]))
    cannot_prove("a banknote payment over the $1,000 cap",
                 lambda: hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [("w7", 500_000_000)],
                                         [(alice.vk, alice.acct, 600_000_000), (bob.vk, bob.acct, 600_000_000)]))

    check("the $600 payment states the $100-$1,000 band", bn1.get("band") == [100_000_000, 1_000_000_000])
    check("a banknote payment with no outputs states no band", "band" not in bn0)
    bn2, pn2, *_ = hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 40_000_000)])
    check("a $40 payment states the $10-$100 band and passes",
          bn2.get("band") == [10_000_000, 99_999_999] and hd.check(bn2, pn2) is None)
    cannot_prove("a banknote payment under $10 (that is a coin)",
                 lambda: hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 5_000_000)]))
    cannot_prove("a $600 payment claiming the $10-$100 band",
                 lambda: hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 600_000_000)],
                                         band=(10_000_000, 99_999_999)))
    cannot_prove("a $40 payment claiming the $100-$1,000 band",
                 lambda: hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 40_000_000)],
                                         band=(100_000_000, 1_000_000_000)))

    import dataclasses
    met = dataclasses.replace(bn, bands=((10_000_000, 100_000_000), (100_000_000, 1_000_000_000)))
    for prof, low, on in ((met, (10_000_000, 100_000_000), False), (bn, (10_000_000, 99_999_999), True)):
        try:
            b, *_ = hd.make_payment(prof, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 100_000_000)], band=low)
            got = b["band"]
        except Exception:
            got = None
        check(f"S13, exactly $100 in the lower band, bands {'apart: cannot be proved' if on else 'meeting: proved'}",
              (got is None) == on)
    b100, p100, *_ = hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 100_000_000)])
    b99, p99, *_ = hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 99_999_999)])
    check("S13, $100 goes in the upper band, a millionth of a dollar less in the lower; both pass",
          b100["band"][0] == 100_000_000 and b99["band"][1] == 99_999_999 and hd.check(b100, p100) is None and
          hd.check(b99, p99) is None)
    refused("the band rewritten after proving (low band on a $600 payment)",
            {**bn1, "band": [10_000_000, 99_999_999]}, pn1)
    refused("a band that is not the profile's", {**bn1, "band": [1, 1_000_000_000]}, pn1, "band")
    nb = dict(bn1)
    del nb["band"]
    refused("a banknote payment with outputs and no band", nb, pn1, "band")
    refused("a coin payment that states a band", {**b1, "band": [10_000_000, 99_999_999]}, p1, "band")
    t0 = time.perf_counter()
    for _ in range(3):
        hd.make_payment(bn, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 600_000_000)])
    t["prove_banknote_banded_s"] = (time.perf_counter() - t0) / 3
    t0 = time.perf_counter()
    for _ in range(3):
        hd.check(bn1, pn1)
    t["verify_banknote_banded_s"] = (time.perf_counter() - t0) / 3
    unb = hd.Profile("banknote", toll=10, cap=1_000_000_000, out_bits=30)
    t0 = time.perf_counter()
    for _ in range(3):
        ub, up, *_ = hd.make_payment(unb, bn0["new_head"], nbal0, nfc0, [], [], [(alice.vk, alice.acct, 600_000_000)])
    t["prove_banknote_unbanded_s"] = (time.perf_counter() - t0) / 3
    saved = hd.PROFILES["banknote"]
    hd.PROFILES["banknote"] = unb
    try:
        t0 = time.perf_counter()
        for _ in range(3):
            ok_unb = hd.check(ub, up) is None
        t["verify_banknote_unbanded_s"] = (time.perf_counter() - t0) / 3
    finally:
        hd.PROFILES["banknote"] = saved
    check("the unbanded comparison payment passes under the unbanded profile", ok_unb)
    t["banknote_banded_proof_bytes"] = hd.proof_size(pn1)
    t["banknote_unbanded_proof_bytes"] = hd.proof_size(up)

    print(json.dumps({k: (round(x, 4) if isinstance(x, float) else x) for k, x in t.items()}, indent=1))
    os.makedirs("results", exist_ok=True)
    with open("results/hidden_bench" + ("_compact" if COMPACT else "") + ".json", "w") as f:
        json.dump({"what": "tests/hidden_test.py timings, MEASURED, one thread, this container", **t}, f, indent=1)
    n, ok = len(RESULTS), sum(RESULTS)
    print(f"{ok} of {n} PASS")
    print("ALL PASS" if ok == n else "FAILURES")
    return ok == n

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
