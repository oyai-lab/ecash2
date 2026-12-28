import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecash2 import hidden as hd, zk
sys.path.insert(0, os.path.dirname(__file__))
from hidden_test import Party, genesis, Z

RULE = (10, 20, 10_000, 30)

R = []

def check(name, cond):
    R.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name, flush=True)

coin = hd.COIN
alice, bob = Party("alice"), Party("bob")
b0, p0, bal0, fc0, _ = hd.make_payment(coin, genesis(alice), Z, Z, [], [("wire-1", 5_000_000)], [])
check("opening (public toll) holds", hd.check(b0, p0) is None)
h1 = b0["new_head"]
pay = [(bob.vk, bob.acct, 2_500_000)]

t = time.perf_counter()
b1, p1, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], pay, toll_rule=RULE)
t_make = time.perf_counter() - t
t = time.perf_counter()
r = hd.check(b1, p1, toll_rule=RULE)
t_check = time.perf_counter() - t
check(f"honest private payment, least toll (10 + 5,000 of 2,500,000) holds ({r})", r is None)
check("nothing public shows the toll: fee 0, toll only as fee_c", b1["fee"] == 0 and "fee_c" in b1 and
      "5010" not in json.dumps(b1))
check("its proofs are of exact length", hd.exact_why(b1, p1, toll_rule=RULE) is None)
check("with the rule off the same body is refused (a field the rules do not read)",
      hd.check(b1, p1) == "a field the rules do not read")
check("with the rule off its proofs are not exact", hd.exact_why(b1, p1) is not None)

b2, p2, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], pay, fee=7_777, toll_rule=RULE)
check("a payer rounding up to a larger toll holds", hd.check(b2, p2, toll_rule=RULE) is None)

b3, p3, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 1_000)], toll_rule=RULE)
check("a small total pays the floor and holds", hd.check(b3, p3, toll_rule=RULE) is None)

for nm, fee, why in (("toll under the schedule (5,009 of 2,500,000)", 5_009, "schedule"),
                     ("toll under the floor", 9, "floor")):
    try:
        bx, px, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 1_000 if why == "floor"
                                                                     else 2_500_000)], fee=fee, toll_rule=RULE)
        rx = hd.check(bx, px, toll_rule=RULE)
        check(f"{nm} -> refused ({rx})", rx is not None)
    except (zk.ZkError, ValueError, OverflowError) as e:
        check(f"{nm} -> cannot be proved ({type(e).__name__})", True)

bs = dict(b1)
bs["fee_c"] = b3["fee_c"]
check("toll commitment swapped after proving -> refused", hd.check(bs, p1, toll_rule=RULE) is not None)

bt = dict(b1)
bt["fee"] = 5_000
check("a private tier's toll in the clear -> refused",
      hd.check(bt, p1, toll_rule=RULE) == "a private tier's toll is committed, never in the clear")
pm = {k: v for k, v in p1.items() if k != "toll"}
check("toll proof missing -> refused", hd.check(b1, pm, toll_rule=RULE) is not None)
_, p3b, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], [(bob.vk, bob.acct, 1_000)], fee=5_000, toll_rule=RULE)
check("toll proof borrowed from another body -> refused",
      hd.check(b1, dict(p1, toll=p3b["toll"]), toll_rule=RULE) is not None)
pf = dict(p1, toll=p1["out"][0])
check("another proof in toll's place -> refused", hd.check(b1, pf, toll_rule=RULE) is not None)
bc, pc_, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], pay, toll_rule=RULE, compact=True)
check("a compact body with the hidden toll is refused by the separate-form check",
      hd.check(bc, pc_, toll_rule=RULE) is not None)

try:
    hd.make_payment(coin, h1, bal0, fc0, [], [], pay, fee=5_010 + 2 ** 30 // 10_000 + 1, toll_rule=RULE)
    check("a toll past the schedule's width -> cannot be proved", False)
except zk.ZkError:
    check("a toll past the schedule's width -> cannot be proved", True)

g = genesis(alice)
bo, po, *_ = hd.make_payment(coin, g, Z, Z, [], [("wire-2", 5_000_000)], [(bob.vk, bob.acct, 1_000_000)],
                             toll_rule=RULE)
check("private opening with an output holds, toll_fee proved", hd.check(bo, po, toll_rule=RULE) is None and
      "toll_fee" in po and hd.exact_why(bo, po, toll_rule=RULE) is None)
check("private opening without toll_fee -> refused",
      hd.check(bo, {k: v for k, v in po.items() if k != "toll_fee"}, toll_rule=RULE) is not None)
check("the fee-credit fix off cannot read a hidden toll (it would leave it unbounded) -> refused",
      hd.check(b1, p1, toll_rule=RULE, free_fc=True) is not None)

b4, p4, *_ = hd.make_payment(coin, h1, bal0, fc0, [], [], pay)
check("rule off: public-toll payment holds, no fee_c", hd.check(b4, p4) is None and "fee_c" not in b4)
check("rule off: proof names as before", set(p4) == {"out", "cap", "bal", "fc", "fc_drop", "fc_use", "balance"})

out = {"passed": sum(R), "total": len(R), "rule": RULE, "make_s": round(t_make, 4), "check_s": round(t_check, 4),
       "proof_bytes_on": hd.proof_size(p1), "proof_bytes_off": hd.proof_size(p4),
       "basis": "MEASURED, one run each, 2-core lab; rule ASSUMED"}
print(json.dumps(out))
os.makedirs("results/seed", exist_ok=True)
json.dump(out, open("results/seed/hidden_toll_test.json", "w"), indent=1)
sys.exit(0 if all(R) else 1)
