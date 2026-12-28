import json, os, sys, time
from math import comb
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
from ecash2.core import DoubleSpendCaught, Lab, Params, Refused, Silent, Stall

T, ACCTS = time.time(), int(sys.argv[1]) if len(sys.argv) > 1 else 60
P = Params(n=50, m=54, v=17, u=15, batch_signatures=os.environ.get("ECASH2_BATCH_SIGS") == "1")
lab = Lab(P, seats=600, seed=3)
op = [c.seat for c in lab.checkers[:50]]
shop = lab.open_account("shop", 0)
ws = [lab.open_account(f"a{i}", 1_000_000) for i in range(ACCTS)]

def tries(them):

    ok = []
    for w in them:
        head, last, w.accept_error = w.head, w.last, None
        try:
            w.pay([{"payee": shop.account, "amount": 10_000}])
            if w.accept_error is None:
                ok.append(w)
                continue
        except (Refused, Silent, Stall, DoubleSpendCaught):
            pass
        w.head, w.last = head, last
    return ok

lab.set_behavior(op, "silent")
paid = tries(ws)
stalled = [w for w in ws if w not in paid]
lab.eject(op)
still = [w for w in stalled if w not in tries(stalled)]
new = [lab.open_account(f"n{i}", 1_000_000) for i in range(10)]
new_ok = tries(new)

def none_over(n, k, m, s):
    return sum(comb(k, j) * comb(n - k, m - j) for j in range(s + 1)) / comb(n, m)

exp = 1 - sum(comb(50, a) * comb(550, 54 - a) / comb(600, 54) * none_over(546, 50 - a, 17, 2) for a in range(5))
out = {"accounts": ACCTS, "stalled": len(stalled), "expected_share_stalled": round(exp, 3),
       "still_stalled_after_replacement": len(still), "new_accounts_paid": f"{len(new_ok)} of {len(new)}", "seconds": round(time.time() - T, 1)}
print(json.dumps(out, indent=1))
json.dump(out, open(os.path.join(R, "results", "operator_silent_test.json"), "w"), indent=1)
