import importlib.util
import json
import os
import subprocess
import sys
import threading
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2 import desk as new_desk, exchange as new_x
from ecash2.core import Lab, Params, Refused, Silent, Stall

BEFORE = "6eb9ce7"
SMALL = dict(n=5, m=7, v=5, u=4)
USD, EUR, BTC = 0, 1, 2

def before(name):

    src = subprocess.run(["git", "show", f"{BEFORE}:ecash2/ecash2/{name}.py"], cwd=HERE, capture_output=True, text=True,
                         check=True).stdout.replace("from .exchange import", "from .exchange_before import")
    spec = importlib.util.spec_from_loader(f"ecash2.{name}_before", loader=None)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    exec(compile(src, f"{name}@{BEFORE}", "exec"), m.__dict__)
    return m

def wraps(X, D):

    c = X.Counter()
    try:
        bids = [c.book.commit("mallory", USD, EUR, 2**62) for _ in range(3)]
    except ValueError as e:
        return False, f"refused on entry ({e})"
    _, nets, _ = c.auction(bids)
    return nets["mallory"][USD] >= 0, f"sold 3 x 2^62, net {nets['mallory'][USD]}"

def sealed(X, c, opening):

    h = c.book._digest(*opening)
    c.book.commits[h] = None
    return h, opening

def stops(X, D):

    worst = []
    for name, make in (("2^70 units", lambda c: sealed(X, c, ("m", USD, EUR, 2**70, None, "x"))),
                       ("wrong opening", lambda c: ("00" * 32, ("m", USD, EUR, 5, None, "x"))),
                       ("not a bid", lambda c: ("00" * 32, None)),
                       ("sells a currency no one has", lambda c: sealed(X, c, ("m", 7, EUR, 5, None, "x"))),
                       ("limit is text", lambda c: sealed(X, c, ("m", USD, EUR, 5, "cheap", "x")))):
        c = X.Counter(allowance_usd=1.0)
        c.convert("bob", USD, EUR, 30_000_000)
        bid = make(c)
        try:
            _, nets, _ = c.auction([bid])
            if nets["bob"][EUR] <= 0:
                worst.append(name + ": bob got nothing")
        except Exception as e:
            worst.append(f"{name}: {type(e).__name__}")
            continue
        if not any(x[0] is bid for x in c.last.dropped):
            worst.append(name + ": taken")
    return bool(worst), "; ".join(worst) or "each dropped alone, bob paid"

def drifts(X, D):

    c = X.Counter(allowance_usd=1.0)
    ref = float(c.posted[EUR])
    for _ in range(10):
        c.auction([c.book.commit("a", USD, BTC, 10**8), c.book.commit("b", BTC, USD, 111_111)])
    moved = float(c.posted[EUR]) / ref - 1
    return abs(moved) > 1e-9, f"the euro moved {moved:+.1%} in ten auctions"

def races(X, D):

    class Slow(dict):
        def __getitem__(self, k):
            v = dict.__getitem__(self, k)
            time.sleep(0.05)
            return v
    c = X.Counter(allowance_usd=100.0)
    c.allow.pos = Slow(c.allow.pos)
    got = []
    ts = [threading.Thread(target=lambda: got.append(c.convert("p", USD, EUR, 80_000_000).instant)) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return sum(got) == 2, f"{sum(got)} of 2 conversions of $80 went at once under a $100 allowance"

def limit_kept(X, D):

    c = X.Counter()
    ref = c.posted
    lim = float(ref[USD] / ref[EUR])
    a, b = c.book.commit("a", USD, EUR, 10**9, lim), c.book.commit("b", EUR, USD, round(10**9 / 1.08))
    _, nets, _ = c.auction([a, b])
    n = nets["a"]
    return n[USD] != 0 and n[EUR] + 1 < -n[USD] * lim, f"a's net {n}"

def setup(X, D, allowance, stake=200_000_000, fl=None):
    lab = Lab(Params(**SMALL), seats=40, seed=7, stake=stake)
    a, e = lab.open_account("alice", 9_000_000), lab.open_account("emile", 0, cur="EUR")
    f = lab.open_account("fay", 0, cur="EUR")
    return lab, a, e, f, D.Desk(lab, X.Counter(allowance_usd=allowance), fl)

def took_and_kept(X, D):

    lab, a, e, _, d = setup(X, D, 1e4, fl={"USD": 10_000_000, "EUR": 500_000, "BTC": 20_000})
    b0, why, out = a.balance(), "", None
    try:
        out = d.pay_across(a, "USD", e.account, "EUR", 2_000_000)[1]
    except (Refused, Silent, Stall) as x:
        why = str(getattr(x, "why", x))
    lost = b0 - a.balance()
    return lost > 0 and out is None, f"alice is out {lost / 1e6:.2f} dollars, emile paid: {out is not None}; {why}"

def to_nothing(X, D):

    lab, a, _, _, d = setup(X, D, 1e4)
    z = lab.open_account("zoe", 0, cur="BTC")
    b0, why, out = a.balance(), "", None
    try:
        out = d.pay_across(a, "USD", z.account, "BTC", 500)[1]
    except (Refused, Silent, Stall) as x:
        why = str(getattr(x, "why", x))
    return a.balance() < b0 and out is None, f"alice is out {b0 - a.balance()} micro-dollars; {why}"

def failing_payout(d, lab, cur, times):

    w, left = d.acct[cur], [times]
    real = w.pay

    def pay(outputs, folds=(), **kw):
        if outputs and left[0] > 0:
            left[0] -= 1
            raise Stall("signers down")
        return real(outputs, folds, **kw)
    w.pay = pay

def drops_the_rest(X, D):

    lab, a, e, f, d = setup(X, D, 1.0)
    d.pay_across(a, "USD", e.account, "EUR", 1_500_000)
    d.pay_across(a, "USD", f.account, "EUR", 1_400_000)
    failing_payout(d, lab, "EUR", 1)
    try:
        _, outs = d.auction()
    except Stall as x:
        return True, f"the auction stopped ({x}); the second payee is unpaid, and {len(d.waiting)} bids of a closed book remain"
    paid = {o[0]: o[3] for o in outs}
    ok = paid[e.account] is None and paid[f.account] is not None and len(d.owed) == 1
    owed = d.owed[0]
    ok = ok and d.settle() == [] and owed.paid
    e.pay([], [lab.credit(owed.leg_out, 0)])
    b = d.acct["EUR"].balance()
    ok = ok and d.settle() == [] and d.acct["EUR"].balance() == b and e.balance() == owed.out
    return not ok, "the second payee was paid; the first stayed owed, then was paid once"

def instant_interrupted(X, D):

    lab, a, e, _, d = setup(X, D, 1e4)
    failing_payout(d, lab, "EUR", 1)
    try:
        d.pay_across(a, "USD", e.account, "EUR", 2_000_000)
    except Stall as x:
        return True, f"alice paid; the desk stopped ({x}) and kept no record"
    x = d.owed[0]
    ok = not x.paid and d.settle() == [] and x.paid and x.out == 1_851_851
    return not ok, "the debt stayed on record and was paid on the next try"

ATTACKS = [(wraps, "S21", "a huge order wraps the settlement"), (stops, "S12", "one bad bid stops the auction"),
           (drifts, "S12", "a currency nobody trades loses value"), (races, "S12", "two conversions pass one limit"),
           (took_and_kept, "S12", "the counter takes money it cannot pass on"),
           (to_nothing, "S12", "a payment rounds to nothing"),
           (instant_interrupted, "S12", "an interrupted conversion is forgotten"),
           (drops_the_rest, "S21", "one failed payout drops the payees behind it")]

def main():
    t0, rows = time.time(), []
    old = before("exchange"), before("desk")
    for fn, item, name in ATTACKS:
        with np.errstate(all="ignore"):
            off, on = fn(*old), fn(new_x, new_desk)
        ok = off[0] and not on[0]
        rows.append({"item": item, "attack": name, "before": off, "now": on, "pass": bool(ok)})
        print(f"[{'PASS' if ok else 'FAIL'}] {item}, {name}\n      before: {'works' if off[0] else 'fails'}: {off[1]}"
              f"\n      now:    {'works' if on[0] else 'fails'}: {on[1]}", flush=True)
    c = [limit_kept(*old), limit_kept(new_x, new_desk)]
    ok = not c[0][0] and not c[1][0]
    rows.append({"item": "control", "attack": "a limit at the rate is kept", "before": c[0], "now": c[1], "pass": ok})
    print(f"[{'PASS' if ok else 'FAIL'}] control, a bid at its limit: {c}")
    n = sum(r["pass"] for r in rows)
    print(f"{'ALL PASS' if n == len(rows) else 'SOME FAILED'} ({n} of {len(rows)}) in {time.time() - t0:.1f} s")
    json.dump({"before": BEFORE, "passed": n, "total": len(rows), "rows": rows},
              open(os.path.join(HERE, "..", "results", "exchange_attacks.json"), "w"), indent=1, default=str)
    return n == len(rows)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
