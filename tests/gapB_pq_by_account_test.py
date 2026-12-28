import copy
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from ecash2.core import Lab, Params, Refused, default_params, seed_preset
from ecash2 import pqaccount
from ecash2.recursive import hook

SEATS = int(os.environ.get("LAB_SEATS", "400"))
ok, fails = 0, []

def t(name, cond):
    global ok
    if cond:
        ok += 1
    else:
        fails.append(name)
    print(("PASS " if cond else "FAIL ") + name, flush=True)

def lab(by_account):
    P = default_params(hidden_amounts=True, pq_step_proof=True, pq_hidden_form=True, pq_by_account=by_account)
    L = Lab(P, seats=SEATS, seed=7, stake=10**12)
    return P, L

def pq(c):
    return c is not None and hook._hq(c) is not None

def refuses(f):
    try:
        f()
    except Refused as x:
        return str(x.why if hasattr(x, "why") else x)
    return None

def main():
    t0 = time.time()
    t("params: off in Params() and intro126", Params().pq_by_account is False
      and Params(**seed_preset("intro126")).pq_by_account is False)
    try:
        default_params(hidden_amounts=True, pq_by_account=True)
        t("params: needs pq_hidden_form", False)
    except ValueError:
        t("params: needs pq_hidden_form", True)

    P, L = lab(False)
    a, b, c = L.open_account("a", 500_000_000), L.open_account("b", 0), L.open_account("c", 0)
    c1 = a.pay([{"payee": b.account, "amount": 20_000_000}])
    t("off: the opening and the first payment carry the form", pq(c1.prev) and pq(c1))
    c2 = a.pay([{"payee": b.account, "amount": 6_000_000}, {"payee": c.account, "amount": 6_000_000}])
    t("off: two outputs go through, classical (the form dropped)", not pq(c2) and getattr(a, "accept_error", None) is None)
    c3 = a.pay([{"payee": b.account, "amount": 10_000_000}])
    t("off: and the account stays classical after", not pq(c3) and getattr(a, "accept_error", None) is None)
    hook.close_all()

    P, L = lab(True)
    a, b, c = L.open_account("a", 500_000_000), L.open_account("b", 0), L.open_account("c", 0)
    x = L.open_account("x", 0)
    t("zero opening: an account opened with a zero balance is not yet set (its first payment decides)",
      pqaccount.account_pq(x.last, P, L.roster) is None and pqaccount.account_pq(b.last, P, L.roster) is None)
    t("on: an account opened with money has its form set by its opening (quantum-safe)",
      pqaccount.account_pq(a.last, P, L.roster) is True)
    c1 = a.pay([{"payee": b.account, "amount": 20_000_000}])
    t("on: the opening and the first payment carry the form, accepted",
      pq(c1.prev) and pq(c1) and getattr(a, "accept_error", None) is None)
    t("on: account a is quantum-safe", pqaccount.account_pq(a.last) is True)
    head = dict(a.head)
    why = refuses(lambda: a.pay([{"payee": b.account, "amount": 6_000_000}, {"payee": c.account, "amount": 6_000_000}]))
    t("on: the wallet refuses a payment the form does not cover (two outputs)", why is not None and "pq_by_account" in why)
    t("on: and the account's head did not move", a.head == head)

    cx = copy.deepcopy(c1)
    cx.body.pop("pq")
    cx.body["outputs"] = list(cx.body["outputs"]) * 2
    t("checker: the step proof's own check lets an uncovered body without the form pass", hook.check_hidden(P, cx) is None)
    t("checker: pq_by_account refuses it", pqaccount.check(P, cx) is not None)
    t("checker: the honest payment passes", pqaccount.check(P, c1) is None and hook.check(P, c1) is None)
    Poff = default_params(hidden_amounts=True, pq_step_proof=True, pq_hidden_form=True)
    t("checker: with the switch off the rule says nothing", pqaccount.check(Poff, cx) is None)

    cb = b.pay([{"payee": a.account, "amount": 10_000_000}], [L.credit(c1, 0)])
    t("zero opening: b's first body (folding a quantum-safe credit) carries the form, accepted",
      pq(cb) and getattr(b, "accept_error", None) is None and pqaccount.account_pq(b.last) is True)

    xs = [a.pay([{"payee": x.account, "amount": 10_000_000 + i}]) for i in range(3)]
    why = refuses(lambda: x.pay([{"payee": b.account, "amount": 10_000_000}], [L.credit(k, 0) for k in xs]))
    t("rule: a first body outside the form folding quantum-safe credits is refused (wallet)",
      why is not None and "4327" in why)

    cz = copy.deepcopy(c1)
    cz.body.pop("pq")
    cz.body["outputs"] = list(cz.body["outputs"]) * 2
    cz.folds = [L.credit(xs[0], 0)]
    t("rule: the checker rule refuses a body without the form folding a quantum-safe credit",
      "4327" in (pqaccount.check(P, cz, L.roster) or ""))
    cz.folds = []
    t("rule: the same body folding nothing gets the account rule's refusal instead",
      "4322" in (pqaccount.check(P, cz, L.roster) or ""))

    cx1 = x.pay([{"payee": c.account, "amount": 10_000_000}], [L.credit(k, 0) for k in xs[:2]])
    t("zero opening: x's first body folding two quantum-safe credits carries the form, accepted",
      pq(cx1) and getattr(x, "accept_error", None) is None and pqaccount.account_pq(x.last, P, L.roster) is True)
    cx2 = x.pay([], [L.credit(xs[2], 0)])
    t("and x keeps the form on its next body", pq(cx2) and getattr(x, "accept_error", None) is None)
    print(f"gapB_pq_by_account_test: {ok} of {ok + len(fails)} passed in {time.time() - t0:.0f} s")
    hook.close_all()
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
