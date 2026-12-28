import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params
from ecash2.desk import Desk
from ecash2.exchange import default_counter

USD, EUR = 0, 1
D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "desk_funded_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def main():
    t0 = time.time()
    P = Params(n=5, m=7, v=5, u=4)
    lab = Lab(P, seats=40, seed=7, stake=200_000_000)
    a = lab.open_account("alice", 5_000_000)
    e = lab.open_account("emile", 0, cur="EUR")
    c = default_counter({"eu": [0, 100 * D, 0]}, allowance_usd=1.0)
    desk = Desk(lab, c)
    leg_in, leg_out, got = desk.pay_across(a, "USD", e.account, "EUR", 1_500_000)
    who = f"desk:{leg_in.digest().hex()}"
    check("waits_funded_and_sealed", leg_out is None and got == 0 and len(desk.waiting) == 1 and
          len(c.funds.locks) == 1 and who in c.funds.bal and c.book.sealed,
          f"locks {len(c.funds.locks)}; sealed {len(c.book.sealed)}")
    eu, _ = c.book.commit("eu", EUR, USD, 1_300_000)
    p, outs = desk.auction()
    check("paid_at_one_price", len(outs) == 1 and outs[0][2] > 0 and outs[0][3] is not None,
          f"{outs[0][2] if outs else None} micro-euros")
    check("locks_settled_and_desk_ledger_cleared", not c.funds.locks and who not in c.funds.bal and
          c.funds.bal["eu"][USD] > 0, {k: v for k, v in c.funds.bal.items()})
    e2 = e.balance()
    e.pay([], [lab.credit(outs[0][3], 0)])
    check("payee_folds_the_auction_leg", e.balance() == e2 + outs[0][2])

    hc = default_counter({"eu": [0, 100 * D, 0]}, hidden=True, allowance_usd=1.0)
    h = Desk(lab, hc)
    bal0 = a.balance()
    leg_in, leg_out, got = h.pay_across(a, "USD", e.account, "EUR", 1_500_000)
    who = f"desk:{leg_in.digest().hex()}"
    x = h.waiting[0] if h.waiting else None
    check("hidden_funds_desk_waits_locked", leg_out is None and x is not None and len(hc.funds.locks) == 1 and
          a.balance() < bal0 and who in hc.funds.ledger and hc.funds.ledger_opens(who), len(hc.funds.locks))
    try:
        hc.funds.fund(x.folded.digest(), who, USD, 1_500_000)
        check("hidden_deposit_one_credit_funds_once", False, "taken twice")
    except ValueError as err:
        check("hidden_deposit_one_credit_funds_once", "already funded" in str(err), err)
    Dx, rx, prx = hc.funds.deposit(b"another-credit", "mallory", USD, 1_000)
    try:
        hc.funds.accept_deposit(b"another-credit", "mallory", USD, 1_000_000, Dx, prx)
        check("hidden_deposit_must_hold_the_amount", False, "taken")
    except ValueError as err:
        check("hidden_deposit_must_hold_the_amount", "does not hold" in str(err), err)
    hc.book.commit("eu", EUR, USD, 1_300_000)
    p2, outs2 = h.auction()
    check("hidden_funds_desk_paid_at_one_price", len(outs2) == 1 and outs2[0][2] > 0 and outs2[0][3] is not None
          and not hc.funds.locks and who not in hc.funds.ledger and hc.funds.ledger_opens("eu"),
          f"{outs2[0][2] if outs2 else None} micro-euros")
    PF = Params(n=5, m=7, v=5, u=4, funded_counter=True)
    labf = Lab(PF, seats=40, seed=7, stake=200_000_000)
    d1, d0 = Desk(labf), Desk(lab)
    check("params_funded_counter_picks_the_ruled_counter", d1.counter.own and d1.counter.sys_full and
          d1.counter.funds is not None and d0.counter.funds is None and not d0.counter.lay)
    RES.append({"seconds": round(time.time() - t0, 1)})

if __name__ == "__main__":
    main()
    n = sum(1 for x in RES if x.get("pass"))
    m = sum(1 for x in RES if "pass" in x)
    print(f"{n} of {m} pass")
    json.dump({"checks": RES, "pass": n, "of": m, "basis": "MEASURED, 2-core lab"}, open(OUT, "w"), indent=1)
    sys.exit(0 if n == m else 1)
