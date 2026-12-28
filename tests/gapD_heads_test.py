import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Refused, default_params, seed_preset
from ecash2.desk import Desk

RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "heads_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def lab_for(**kw):
    P = Params(n=5, m=7, v=5, u=4, funded_counter=True, **kw)
    return Lab(P, seats=40, seed=7, stake=200_000_000)

def raises(f, *a, **k):
    try:
        f(*a, **k)
        return None
    except (Refused, ValueError) as e:
        return str(e)

def main():
    t0 = time.time()
    check("off_in_Params", Params().counter_head_funds is False)
    check("off_in_intro126", default_params().counter_head_funds is False)
    check("needs_funded_counter", refused(counter_head_funds=True) is not None)
    lab = lab_for()
    d = Desk(lab)
    w = lab.open_account("maker", 50_000_000)
    check("refused_with_switch_off", raises(d.deposit, w, "USD", 1_000_000) is not None)

    for hidden in (False, True):
        tag = "hidden" if hidden else "plain"
        lab = lab_for(counter_head_funds=True, counter_hidden=hidden)
        d = Desk(lab)
        w = lab.open_account("maker", 50_000_000)
        e = lab.open_account("maker-eur", 0, cur="EUR")
        b0, dk0 = w.balance(), d.acct["USD"].balance()
        d.deposit(w, "USD", 20_000_000)
        f = d.counter.funds
        check(f"{tag}.deposit_exact", f.bal[w.account][0] == 20_000_000 and d.acct["USD"].balance() - dk0
              == 20_000_000 and b0 - w.balance() >= 20_000_000, dict(funds=f.bal[w.account], paid=b0 - w.balance()))
        if hidden:
            check("hidden.ledger_opens", f.ledger_opens(w.account))
            ref = next(iter(f.refs))
            check("hidden.credit_used_twice_refused", raises(f.fund, ref, w.account, 0, 5) is not None)
        check(f"{tag}.wrong_currency_refused", raises(d.deposit, w, "EUR", 1_000) is not None)
        check(f"{tag}.zero_refused", raises(d.deposit, w, "USD", 0) is not None)
        check(f"{tag}.over_free_refused", raises(d.withdraw, w.account, "USD", 20_000_001) is not None)

        c = d.counter
        if not hidden:

            l2 = lab.open_account("maker2-eur", 50_000_000, cur="EUR")
            d.deposit(l2, "EUR", 20_000_000)
            held_before = d.backed()
            c.book.commit(w.account, 0, 1, 10_000_000, None)
            c.book.commit(l2.account, 1, 0, 8_000_000, None)
            d.auction()
            got = f.bal[w.account][1]
            check("plain.bid_cleared", got > 0, dict(eur=got, usd=f.bal[w.account][0]))
            cert = d.withdraw(w.account, "EUR", got, to=e.account)
            e.pay([], [lab.credit(cert, 0)])
            check("plain.withdrawn_to_head", e.balance() == got and f.bal[w.account][1] == 0, e.balance())
            held = d.backed()
            check("plain.funds_within_desk_accounts", all(h <= d.acct[x].balance() for h, x in
                                                          zip(held, ("USD", "EUR", "BTC"))),
                  dict(held=held, before=held_before))
            d.withdraw(w.account, "USD", f.bal[w.account][0])
            check("plain.withdraw_rest", f.bal[w.account][0] == 0)
        else:
            d.withdraw(w.account, "USD", 5_000_000)
            check("hidden.withdraw_ledger_opens", f.bal[w.account][0] == 15_000_000 and f.ledger_opens(w.account))

    desks, pt = {}, {False: [], True: []}
    for on in (False, True):
        lt = lab_for(counter_head_funds=on)
        desks[on] = (Desk(lt), lt.open_account("alice", 50_000_000), lt.open_account("emile", 0, cur="EUR"))
    for r in range(6):
        for on in ((False, True) if r % 2 == 0 else (True, False)):
            dd, at, et = desks[on]
            t1 = time.perf_counter()
            dd.pay_across(at, "USD", et.account, "EUR", 300_000)
            pt[on].append(time.perf_counter() - t1)
    p0, p1 = statistics.median(pt[False]), statistics.median(pt[True])
    check("timing.payment_across_currencies", p1 / p0 <= 1.10, dict(pay_ms_off=round(p0 * 1e3, 1),
                                                                    pay_ms_on=round(p1 * 1e3, 1),
                                                                    ratio=round(p1 / p0, 3), each_arm=6))
    TIMING.update(pay_ms_off=p0 * 1e3, pay_ms_on=p1 * 1e3, pay_ratio=p1 / p0)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_heads_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
