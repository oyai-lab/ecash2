import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import LAB_RATES, rate_at, stage1_applies, body_rate, Lab, Params, Refused, Stall, DoubleSpendCaught, head_currency, wire_currency
from ecash2 import hidden
from ecash2.desk import Desk
from ecash2.exchange import Counter, MINOR, REF_MAJOR

HIDDEN = len(sys.argv) > 1 and sys.argv[1] == "hidden"
SMALL = dict(n=5, m=7, v=5, u=4)
RESULTS = []

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def refused(name, fn, why=None):
    try:
        fn()
        check(name + " -> refused", False, "it went through")
    except (Refused, Stall, DoubleSpendCaught) as e:
        w = getattr(e, "why", str(e))
        check(name + " -> refused", why is None or why in w, w)

def arm(fix_on):

    kw = dict(hidden_amounts=True, profile="coin", call_timeout=60.0) if HIDDEN else {}
    P = Params(**SMALL, **kw)
    if not fix_on:
        P = P.off("currency_match")

    return P, Lab(P, seats=40, seed=7, stake=200_000_000)

def main():
    t0 = time.time()
    P, lab = arm(True)
    a = lab.open_account("alice", 5_000_000)
    e = lab.open_account("emile", 0, cur="EUR")
    z = lab.open_account("zoe", 0, cur="BTC")
    check("a dollar wire and head are unchanged (no currency field)", "cur" not in lab.wire("x", 1) and
          "cur" not in a.head)
    check("each account's currency is its opening wire's", [head_currency(lab.roster, w.head) for w in (a, e, z)] ==
          ["USD", "EUR", "BTC"])
    refused("a euro wire into a dollar account", lambda: a.pay([], [lab.wire(a.account, 1_000_000, cur="EUR")]),
            "wire in EUR")
    refused("an opening wire in an unknown currency", lambda: lab.open_account("yen", 0, cur="JPY"),
            "no known currency")
    cert = a.pay([{"payee": e.account, "amount": 1_000_000}])
    refused("emile (euros) folds a dollar credit", lambda: e.pay([], [lab.credit(cert, 0)]), "credit in USD")

    check("the core's posted rates are the exchange's reference", all(
        abs(LAB_RATES[k][0] / LAB_RATES[k][1] - r * 1e6 / m) < 1e-9 for k, m, r in zip(("USD", "EUR", "BTC"), MINOR,
                                                                                      REF_MAJOR)))
    bn = {k: hidden.in_units(hidden.BANKNOTE, LAB_RATES[k]).bands for k in LAB_RATES}
    check("the $100 line falls between the two bands in every currency", all(
        not stage1_applies(P, {"old_head": w.head, "new_head": w.head, "band": list(bn[k][0])}, lab.roster) and
        stage1_applies(P, {"old_head": w.head, "new_head": w.head, "band": list(bn[k][1])}, lab.roster)
        for k, w in (("USD", a), ("EUR", e), ("BTC", z))), str(bn))
    check("S13: in every currency the upper band starts one minor unit above the lower one's end", all(
        b[0][1] + 1 == b[1][0] for b in bn.values()), str(bn))
    odd = {r: hidden.in_units(hidden.BANKNOTE, r).bands for r in ((27, 25), (1, 3), (7, 3), (899, 1), (1, 1000))}
    check("S13: the same at awkward rates: no amount in two bands, none in between", all(
        b[0][1] + 1 == b[1][0] for b in odd.values()))
    old = {"old_head": e.head, "new_head": dict(e.head, epoch=lab.roster.current())}
    lab.roster.post_rates({"EUR": (11, 10)})
    lab.tick()
    check("a new rate starts with its epoch; a payment dated before keeps its own", body_rate(P, lab.roster, old) ==
          (27, 25) and rate_at(P, lab.roster, "EUR", lab.roster.current()) == (11, 10))
    lab.roster.post_rates({"EUR": (27, 25)})
    lab.tick()

    desk = Desk(lab, Counter(allowance_usd=10_000.0))
    before = a.balance()
    leg_in, leg_out, got = desk.pay_across(a, "USD", e.account, "EUR", 2_000_000)
    want = int(2_000_000 * (REF_MAJOR[0] / MINOR[0]) / (REF_MAJOR[1] / MINOR[1]))
    check("instant conversion pays the posted rate, rounded down", got == want, f"{got} micro-euros, want {want}")
    e.pay([], [lab.credit(leg_out, 0)])
    check("emile folds the euro leg", e.balance() == got, str(e.balance()))
    check("alice's dollars went to the counter's dollar account", before - a.balance() == 2_000_000 and
          desk.acct["USD"].balance() >= 2_000_000)
    lo2 = desk.pay_across(e, "EUR", z.account, "BTC", 500_000)[1]
    z.pay([], [lab.credit(lo2, 0)])
    check("emile pays zoe in bitcoin through the counter", z.balance() > 0, f"{z.balance()} sat")

    small = Desk(lab, Counter(allowance_usd=1.0))
    leg_in, leg_out, got = small.pay_across(a, "USD", e.account, "EUR", 1_500_000)
    check("above the allowance the payee leg waits for the auction", leg_out is None and got == 0 and
          len(small.waiting) == 1)
    p, outs = small.auction()
    check("the auction pays the waiting payee in euros", len(outs) == 1 and outs[0][2] > 0 and outs[0][3] is not None,
          f"{outs[0][2] if outs else None} micro-euros")
    e2 = e.balance()
    e.pay([], [lab.credit(outs[0][3], 0)])
    check("emile folds the auction leg", e.balance() == e2 + outs[0][2])

    P0, lab0 = arm(False)
    a0 = lab0.open_account("alice", 5_000_000)
    e0 = lab0.open_account("emile", 0, cur="EUR")
    c0 = a0.pay([{"payee": e0.account, "amount": 1_000_000}])
    try:
        e0.pay([], [lab0.credit(c0, 0)])
        hole = e0.balance() == 1_000_000
    except (Refused, Stall, DoubleSpendCaught):
        hole = False
    check("fix off: a dollar credit folds into a euro account one for one (the hole)", hole)

    n, ok = len(RESULTS), sum(RESULTS)
    print(f"currency_test ({'hidden coin' if HIDDEN else 'clear'}): {ok} of {n} PASS in {time.time() - t0:.1f} s")
    sys.exit(0 if ok == n else 1)

if __name__ == "__main__":
    main()
