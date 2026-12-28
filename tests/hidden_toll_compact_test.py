import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecash2 import hidden as hd, zk, compact as cp
sys.path.insert(0, os.path.dirname(__file__))
from hidden_test import Party, genesis, Z

RULE = (10, 20, 10_000, 30)
R = []

def check(name, cond):
    R.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name, flush=True)

coin = hd.COIN
alice, bob = Party("alice"), Party("bob")
b0, p0, bal0, fc0, _ = hd.make_payment(coin, genesis(alice), Z, Z, [], [("wire-1", 5_000_000)], [], compact=True)
check("opening (public toll), compact, holds", hd.check(b0, p0, compact=True) is None)
h1 = b0["new_head"]
pay = [(bob.vk, bob.acct, 2_500_000)]

tm, tc = [], []
for _ in range(5):
    t = time.perf_counter()
    b1, p1, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], pay, toll_rule=RULE, compact=True)
    tm.append(time.perf_counter() - t)
    t = time.perf_counter()
    r = hd.check(b1, p1, toll_rule=RULE, compact=True)
    tc.append(time.perf_counter() - t)
check(f"honest private payment, compact, least toll holds ({r})", r is None)
check("proof names: rp and balance only", set(p1) == {"rp", "balance"})
check("nothing public shows the toll: fee 0, toll only as fee_c", b1["fee"] == 0 and "fee_c" in b1 and
      "5010" not in json.dumps(b1))
check("exact length with the rule", hd.exact_why(b1, p1, compact=True, toll_rule=RULE) is None)
check("compact check without the rule -> refused (fee_c is a field it does not read)",
      hd.check(b1, p1, compact=True) == "a field the rules do not read")
check("separate-form check of a compact body -> refused", hd.check(b1, p1, toll_rule=RULE) is not None)

b2, p2, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], pay, fee=7_777, toll_rule=RULE, compact=True)
check("rounding up to a larger toll holds", hd.check(b2, p2, toll_rule=RULE, compact=True) is None)
b3, p3, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 1_000)], toll_rule=RULE, compact=True)
check("a small total pays the floor and holds", hd.check(b3, p3, toll_rule=RULE, compact=True) is None)

for nm, fee, amt in (("toll under the schedule (5,009 of 2,500,000)", 5_009, 2_500_000),
                     ("toll under the floor", 9, 1_000),
                     ("toll past the schedule's width", 5_010 + 2 ** 30 // 10_000 + 1, 2_500_000)):
    try:
        bx, px, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, amt)], fee=fee,
                                     toll_rule=RULE, compact=True)
        rx = hd.check(bx, px, toll_rule=RULE, compact=True)
        check(f"{nm} -> refused ({rx})", rx is not None)
    except (zk.ZkError, ValueError, OverflowError) as e:
        check(f"{nm} -> cannot be proved ({type(e).__name__})", True)
bs = dict(b1, fee_c=b3["fee_c"])
check("toll commitment swapped after proving -> refused", hd.check(bs, p1, toll_rule=RULE, compact=True) is not None)
check("a private tier's toll in the clear -> refused",
      hd.check(dict(b1, fee=5_010), p1, toll_rule=RULE, compact=True) ==
      "a private tier's toll is committed, never in the clear")
check("rp from another body -> refused", hd.check(b1, dict(p1, rp=p3["rp"]), toll_rule=RULE, compact=True) is not None)
check("body without fee_c -> refused",
      hd.check({k: v for k, v in b1.items() if k != "fee_c"}, p1, toll_rule=RULE, compact=True) is not None)

ctx = hd.body_digest(b1)
check("fee-credit fix off cannot read a hidden toll -> refused",
      hd.check(b1, p1, toll_rule=RULE, compact=True, free_fc=True) is not None)

g = genesis(alice)
bo, po, *_ = hd.make_payment(coin, g, Z, Z, [], [("wire-2", 5_000_000)], [(bob.vk, bob.acct, 1_000_000)],
                             toll_rule=RULE, compact=True)
check("private opening, compact, holds and is exact", hd.check(bo, po, toll_rule=RULE, compact=True) is None and
      hd.exact_why(bo, po, compact=True, toll_rule=RULE) is None)

bank = hd.BANKNOTE
for band in bank.bands:
    w = hd._widths(bank, hd.MAX_OUTPUTS, band, True, toll_bits=RULE[3])
    check(f"banknote band {band}: 16 outputs, opening, toll: {sum(w)} bits fit MAXN {cp.MAXN}", sum(w) <= cp.MAXN)

b4, p4, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], pay, compact=True)
tm0, tc0 = [], []
for _ in range(5):
    t = time.perf_counter()
    b4, p4, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], pay, compact=True)
    tm0.append(time.perf_counter() - t)
    t = time.perf_counter()
    hd.check(b4, p4, compact=True)
    tc0.append(time.perf_counter() - t)
check("rule off: compact public-toll payment holds, no fee_c", hd.check(b4, p4, compact=True) is None and
      "fee_c" not in b4)
w_off, w_on = hd._widths(coin, 1, None, False), hd._widths(coin, 1, None, False, toll_bits=RULE[3])
check("rule off: widths as before", w_off == [24, 63, 63, 63, 63, 63])
med = lambda xs: sorted(xs)[len(xs) // 2]
out = {"passed": sum(R), "total": len(R), "rule": RULE, "make_s_median": round(med(tm), 4),
       "check_s_median": round(med(tc), 4),
       "make_s_median_off": round(med(tm0), 4), "check_s_median_off": round(med(tc0), 4), "rp_bits_off": sum(w_off), "rp_bits_on": sum(w_on),
       "proof_bytes_on": hd.proof_size(p1), "proof_bytes_off": hd.proof_size(p4),
       "basis": "MEASURED, 5 runs, 2-core lab; rule ASSUMED"}
print(json.dumps(out))
os.makedirs("results/seed", exist_ok=True)
json.dump(out, open("results/seed/hidden_toll_compact_test.json", "w"), indent=1)
sys.exit(0 if all(R) else 1)
