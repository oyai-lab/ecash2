import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Stall, default_params, seed_preset, sigs_ok, acceptance_ok,
                         signer_places, verifier_places, head_digest)
from ecash2 import strike

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_strike_test.json")
LABW = dict(strike_draw=200, strike_need=101)

class Clk:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    P0 = Params()
    check("params.off_in_Params", P0.seed_strike is False and P0.strike is False)
    for bad in (dict(seed_strike=True), dict(strike=True, seed_strike=True)):
        try:
            Params(**bad)
            check(f"params.refuses {bad}", False, "accepted")
        except ValueError as e:
            check(f"params.refuses {bad}", True, e)
    try:
        Params(**seed_preset("intro122", strike=True))
        check("params.seed_table_without_it_refuses_strike", False, "accepted")
    except ValueError as e:
        check("params.seed_table_without_it_refuses_strike", True, e)
    D = default_params()
    check("params.on_in_intro126", D.strike and D.seed_strike and D.seed_table, "rule")

def lab_for(strike_on, seed, seats=400, over=None):
    P = default_params(**LABW, **(over or {})) if strike_on else default_params(strike=False, seed_strike=False)
    lab = Lab(P, seats=seats, seed=seed)
    clk = Clk()
    book = None
    if strike_on:
        book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep, path=None)
        book.waited = clk
    return P, lab, book

def silence(P, lab, w, k):
    pl = signer_places(P, lab.roster, w.head)
    vp = set(verifier_places(P, lab.roster, w.head))
    pick = [s for s in pl if s not in vp][-k:]
    lab.set_behavior(pick, "silent")
    return pick

def t_stall_complete():
    P, lab, _ = lab_for(False, 3)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    silence(P, lab, a, P.m - P.n + 1)
    try:
        a.pay([{"payee": shop.account, "amount": 10_000}])
        check("stall.strike_off_43_silent_stalls", False, "paid")
    except Stall as e:
        check("stall.strike_off_43_silent_stalls", True, e)
    P, lab, book = lab_for(True, 3)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    head = dict(a.head)
    table = set(signer_places(P, lab.roster, head)) | set(verifier_places(P, lab.roster, head))
    quiet = silence(P, lab, a, P.m - P.n + 1)
    t = time.perf_counter()
    cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
    dt = time.perf_counter() - t
    TIMES["stalled_payment_with_strike_s"] = dt
    reps = set(got.values())
    others = set(cert.sigs) - reps
    check("complete.one_struck_payment_completes", sigs_ok(P, lab.roster, cert) is None and len(got) == 1
          and set(got) <= set(quiet), f"{got}; {dt:.2f} s (MEASURED, witnesses' 60 s window on a lab clock)")
    check("complete.checker_jury_accepts", acceptance_ok(P, lab.roster, cert) is None)
    check("complete.other_signatures_from_the_one_table", others <= table and not (reps & table),
          f"{len(others)} table seats signed; replacement off the table")
    lab.set_behavior(quiet, "honest")

    c2 = shop.pay([], [{"kind": "credit", "cert_obj": cert, "out": 0}])
    check("complete.payee_folds_the_credit", acceptance_ok(P, lab.roster, c2) is None)
    node, rep = next(iter(got.items()))
    slot = head_digest(head)
    req = [r for r, x in book.requests.items() if x.get("node") == node]

    e_req = book.requests[req[0]]["epoch"] if req else None
    again = strike.pick_replacement(P, lab.roster, head, node, [], book.rep_seed(req[0]), epoch=e_req) if req else None
    check("rep.recomputed_from_published_randomness", again == rep,
          f"{node} -> {rep}; recomputed {again} on epoch {e_req} (now {lab.roster.current()})")
    check("rep.slot_recorded_paid_for_the_body", book.paid.get(slot) == cert.digest())

def t_cap():

    for name, over in (("cap.short_by_cap_plus_1_waits_no_strike", {}),
                       ("cap.cap2_short_by_3_waits_no_strike", dict(strike_cap=2))):
        P, lab, book = lab_for(True, 5, over=over)
        a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
        k = P.m - P.n + P.strike_cap + 1
        got = silence(P, lab, a, k)
        if len(got) < k:
            check(name, False, f"only {len(got)} signer places off the checker tier, need {k}")
            continue
        try:
            strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
            check(name, False, f"paid (cap {P.strike_cap}, {k} silent)")
        except Stall as e:
            check(name, not book.replaced, f"cap {P.strike_cap}, {k} silent: {e}; strikes {len(book.replaced)}")

def t_latency(n=8):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = default_params() if on else default_params(strike=False, seed_strike=False)
        lab = Lab(P, seats=400, seed=41)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = ({"off": [], "on": []} for _ in range(2))
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tp[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm]),
                 "pay_max_s": max(tp[arm]), "fold_max_s": max(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.measured", True, f"pay {rp:.3f}, fold {rf:.3f} of strike off ({n} an arm, interleaved, medians, "
          f"MEASURED); on {out['on']['pay_median_s']:.3f} s / {out['on']['fold_median_s']:.3f} s")

ONLY = sys.argv[1:]
for f in [g for g in (t_params, t_stall_complete, t_cap, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "seed_strike_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
           "basis": "MEASURED, 2-core lab"}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
