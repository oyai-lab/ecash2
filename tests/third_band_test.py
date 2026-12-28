import copy
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Proof, Refused, Stall, DoubleSpendCaught, recheck_folds
from ecash2 import hidden

HIDDEN = len(sys.argv) > 1 and sys.argv[1] == "hidden"
SMALL = dict(n=5, m=7, v=5, u=4)
RESULTS = []
D = 1_000_000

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

class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t

def lab(on):
    kw = dict(hidden_amounts=True, profile="banknote", call_timeout=120.0, stage1_floor=None) if HIDDEN else {}
    P = Params(**SMALL, third_band=on, **kw)

    L = Lab(P, seats=30, seed=11, stake=200_000 * D)
    clk = Clock()
    L.roster.clock = clk
    return P, L, clk

def main():
    t0 = time.time()

    P, L, clk = lab(False)
    a = L.open_account("alice", 6_000 * D)
    b = L.open_account("bob", 0)
    refused("off: a $5,000 payment", lambda: a.pay([{"payee": b.account, "amount": 5_000 * D}]),
            "no band" if HIDDEN else "cap")
    small = a.pay([{"payee": b.account, "amount": 500 * D}])
    check("off: a $500 payment goes through, no due time", "due" not in small.body)
    if not HIDDEN:
        bad = copy.deepcopy(small.body)
        bad["due"] = int(clk() + 240)
        check("off: a body carrying a due time fails the proof check",
              Proof.check(P, bad, [], L.roster) is not None, Proof.check(P, bad, [], L.roster))

    P, L, clk = lab(True)
    a = L.open_account("alice", 20_000 * D)
    b = L.open_account("bob", 0)
    c = L.open_account("carol", 0)
    small = a.pay([{"payee": b.account, "amount": 500 * D}])
    check("on: a $500 payment carries no due time", "due" not in small.body)
    big = a.pay([{"payee": b.account, "amount": 5_000 * D}])
    check("on: a $5,000 payment goes through with its due time", big.body.get("due") == int(clk() + 240),
          f"due {big.body.get('due')}, clock {clk()}")
    if HIDDEN:
        check("on: it is proved under the third band's profile (34-bit outputs)", big.body["profile"] == "large")
    refused("on: a $10,001 payment, funds on hand", lambda: a.pay([{"payee": c.account, "amount": 10_001 * D}]),
            "no band" if HIDDEN else "cap")
    if not HIDDEN:
        nodue = copy.deepcopy(big.body)
        del nodue["due"]
        check("on: a third-band body without its due time fails the proof check",
              "without its due time" in (Proof.check(P, nodue, [], L.roster) or ""), Proof.check(P, nodue, [], L.roster))
        smalldue = copy.deepcopy(small.body)
        smalldue["due"] = int(clk() + 240)
        check("on: a due time on a $500 body fails the proof check",
              "outside the third band" in (Proof.check(P, smalldue, [], L.roster) or ""))

    refused("on: a due time past the window plus the skew",
            lambda: a.pay([{"payee": c.account, "amount": 2_000 * D}], due=int(clk() + 240 + 60)), "window")
    refused("on: a due time already past", lambda: a.pay([{"payee": c.account, "amount": 2_000 * D}],
                                                          due=int(clk() - 1)), "window")
    shorter = a.pay([{"payee": c.account, "amount": 2_000 * D}], due=int(clk() + 60))
    check("on: a shorter window is the payer's choice and goes through", shorter.body["due"] == int(clk() + 60))

    clk.t += 200
    folded = b.pay([], [L.credit(big, 0)])
    check("on: bob folds the $5,000 credit 200 s after it was paid", b.balance() >= 5_000 * D, f"bob {b.balance()}")

    refused("on: carol folds her credit 200 s after a 60 s due time", lambda: c.pay([], [L.credit(shorter, 0)]),
            "third band's due time")

    clk.t += 3600
    vals = recheck_folds(P, L.roster, folded)
    check("on: bob's fold, checked again an hour after the due time, still holds", not isinstance(vals, str), vals)
    check("on: and its proof still checks", Proof.check(P, folded.body, vals, L.roster) is None)

    b.pay([], [L.credit(small, 0)])
    check("on: bob folds the $500 credit an hour later (no due time)", True)

    print(f"{sum(RESULTS)} of {len(RESULTS)} PASS in {time.time() - t0:.0f} s"
          f"{' (hidden)' if HIDDEN else ''}", flush=True)
    sys.exit(0 if all(RESULTS) else 1)

if __name__ == "__main__":
    main()
