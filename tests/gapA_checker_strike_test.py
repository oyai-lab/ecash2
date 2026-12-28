import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, Refused, default_params, seed_preset, acceptance_ok,
                         signer_places, verifier_places, head_digest)
from ecash2 import strike
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_checker_strike_test.json")
LABW = dict(strike_draw=200, strike_need=101)
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 8

class Clk:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)[:600]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail else ""), flush=True)

def t_params():
    P0 = Params()
    check("params.off_in_Params", not P0.strike_verifier and not P0.place_once and P0.strike_cap_checker == 0)
    D = default_params()
    check("params.on_in_intro126", D.strike and D.strike_verifier and D.place_once and D.strike_cap_checker == 13,
          "rule")
    E = Params(**seed_preset("intro126", strike_verifier=False, place_once=False, strike_cap_checker=0))
    check("params.earlier_intro126", not E.strike_verifier and not E.place_once and E.strike)

    E2 = Params(**seed_preset("intro126", strike_verifier=False, place_once=False, strike_cap_checker=0, strike_cap=2))
    check("params.tier_caps", strike.tier_cap(D, False) == D.strike_cap == 29 and strike.tier_cap(D, True) == 13 and
          strike.tier_cap(E, True) == 29 and strike.tier_cap(E2, True) == 2,
          (strike.tier_cap(D, False), strike.tier_cap(D, True), strike.tier_cap(E, True), strike.tier_cap(E2, True)))
    for bad in (dict(place_once=1), dict(strike_cap_checker=-1), dict(strike_cap_checker=1.5)):
        try:
            Params(**bad)
            check(f"params.refuses {bad}", False, "accepted")
        except ValueError as e:
            check(f"params.refuses {bad}", True, e)

def t_placeonce():
    from strike_verifier_test import world, head, certified, acc, testify, strike_cert_unchecked
    from ecash2.strike import StrikeBook

    def scene(once, own, k=13, second=False):
        P, Rr, sks, clk = world(distinct_nodes=True, place_once=once)
        book = StrikeBook(P, Rr, clock=clk)
        Rr.strike_book = book
        h = head()
        vps = verifier_places(P, Rr, h)
        A = certified(P, Rr, sks, h, "payee-A")
        for s in vps[:k]:
            acc(A, sks, s)
        x = vps[-1]
        rq = book.open_request(x, head_digest(head()), P.m + vps.index(x))
        book.publish_randomness(rq)
        clk.t += 61
        strike_cert_unchecked(book, rq, A, testify(book, sks, rq, 251))
        acc(A, sks, book.replaced.get(x))
        if own:
            acc(A, sks, x)
        out = {"A": acceptance_ok(P, Rr, A, check_wires=False)}
        if second:
            B = certified(P, Rr, sks, h, "payee-B")
            for s in vps[:k + 1]:
                acc(B, sks, s)
            acc(B, sks, x)
            out["B"] = acceptance_ok(P, Rr, B, check_wires=False)
        return P, out
    P, o = scene(False, True)
    check("placeonce.off_reproduces_model_62_14_as_15", o["A"] is None, f"u {P.u}: {o['A']}")
    P, o = scene(True, True)
    check("placeonce.on_14_places_refused", o["A"] is not None, o["A"])
    P, o = scene(True, False, k=14)
    check("placeonce.on_15_places_accepted", o["A"] is None, o["A"])
    P, o = scene(True, True, k=14)
    check("placeonce.on_15_places_with_struck_seat_too_accepted", o["A"] is None, o["A"])
    P, o = scene(False, False, k=13, second=True)
    check("placeonce.off_second_body_counts_struck_seat", o["B"] is None, o["B"])
    P, o = scene(True, False, k=13, second=True)
    check("placeonce.on_second_body_without_struck_seat_refused", o["B"] is not None, o["B"])

def t_late():

    from strike_verifier_test import world, head, certified, acc, testify, strike_cert_unchecked
    from ecash2.strike import StrikeBook

    def scene(once, rep_accepts=False, second=False, k=14):
        P, Rr, sks, clk = world(distinct_nodes=True, place_once=once)
        book = StrikeBook(P, Rr, clock=clk)
        Rr.strike_book = book
        h = head()
        vps = verifier_places(P, Rr, h)
        A = certified(P, Rr, sks, h, "payee-A")
        x = vps[-1]
        for s in vps[:k] + [x]:
            acc(A, sks, s)
        out = {"before": acceptance_ok(P, Rr, A, check_wires=False)}
        rq = book.open_request(x, head_digest(h), P.m + vps.index(x))
        book.publish_randomness(rq)
        clk.t += 61
        strike_cert_unchecked(book, rq, A, testify(book, sks, rq, 251))
        out["struck"] = book.replaced.get(x) is not None
        out["after"] = acceptance_ok(P, Rr, A, check_wires=False)
        if rep_accepts:
            acc(A, sks, book.replaced[x])
            out["both"] = acceptance_ok(P, Rr, A, check_wires=False)
        if second:
            B = certified(P, Rr, sks, h, "payee-B")
            for s in vps[:14] + [x]:
                acc(B, sks, s)
            out["B"] = acceptance_ok(P, Rr, B, check_wires=False)
        return P, out
    P, o = scene(True)
    check("late.on_accepted_before_strike", o["before"] is None and o["struck"], o)
    check("late.on_payee_still_passes_after_late_strike", o["after"] is None, o["after"])
    P, o = scene(True, rep_accepts=True, k=13)
    check("late.on_seat_and_replacement_count_once", o["both"] is not None and "14" in str(o["both"]), o["both"])
    P, o = scene(True, rep_accepts=True)
    check("late.on_seat_and_replacement_15_places_accepted", o["both"] is None, o["both"])
    P, o = scene(True, second=True)
    check("late.on_struck_seat_adds_nothing_to_a_second_body", o["B"] is not None and "14" in str(o["B"]), o["B"])
    P, o = scene(False)
    check("late.off_control_still_passes", o["after"] is None, o["after"])

def lab_for(on, seed, seats=400):
    kw = dict(LABW) if on else dict(strike_verifier=False, place_once=False, strike_cap_checker=0)
    P = default_params(**kw)
    lab = Lab(P, seats=seats, seed=seed)
    clk = Clk()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep, path=None)
    book.waited = clk
    return P, lab, book, clk

def quiet_checkers(P, lab, w, k):
    vp = verifier_places(P, lab.roster, w.head)
    sp = set(signer_places(P, lab.roster, w.head))
    pick = [s for s in vp if s not in sp][-k:]
    lab.set_behavior(pick, "silent")
    return pick

def t_stall():
    k = default_params().v - default_params().u + 1
    P, lab, book, clk = lab_for(False, 3)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    quiet_checkers(P, lab, a, k)
    cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
    why = acceptance_ok(P, lab.roster, cert)
    check("stall.strike_verifier_off_7_silent_checkers_wait", why is not None and not got and not book.replaced,
          f"{why}; payer: {getattr(a, "accept_error", None)}")
    P, lab, book, clk = lab_for(True, 3)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    quiet = quiet_checkers(P, lab, a, k)
    t, c0 = time.perf_counter(), clk.t
    cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
    dt, lab_wait = time.perf_counter() - t, clk.t - c0
    TIMES["stalled_payment_one_checker_struck"] = {"wall_s": dt, "lab_clock_wait_s": lab_wait}
    check("stall.on_one_struck_completes", acceptance_ok(P, lab.roster, cert) is None and len(got) == 1 and
          set(got) <= set(quiet), f"{got}; wall {dt:.2f} s, lab clock {lab_wait:.0f} s (strike_window 60 s, MEASURED)")
    head = cert.spent_head()
    table = set(signer_places(P, lab.roster, head)) | set(verifier_places(P, lab.roster, head))
    check("stall.replacement_off_the_table", not (set(got.values()) & table))
    check("stall.slot_recorded_paid_for_the_body", book.paid.get(head_digest(head)) == cert.digest())
    lab.set_behavior(quiet, "honest")
    c2 = shop.pay([], [{"kind": "credit", "cert_obj": cert, "out": 0}])
    check("stall.payee_folds_the_credit", acceptance_ok(P, lab.roster, c2) is None)

def t_many():
    D = default_params()
    k = D.v - D.u + 13
    P, lab, book, clk = lab_for(True, 5)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    quiet_checkers(P, lab, a, k)
    c0 = clk.t
    cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
    TIMES["stalled_payment_13_checkers_struck_lab_clock_s"] = clk.t - c0
    check("many.19_silent_13_struck_completes", acceptance_ok(P, lab.roster, cert) is None and len(got) == 13,
          f"{len(got)} struck; lab clock {clk.t - c0:.0f} s (MEASURED); payer: {getattr(a, "accept_error", None)}")
    P, lab, book, clk = lab_for(True, 7)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    quiet_checkers(P, lab, a, k + 1)
    cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
    why = acceptance_ok(P, lab.roster, cert)
    check("many.20_silent_over_cap_waits_no_strike", why is not None and not got and not book.replaced and
          not any(book.drawn.values()), f"{why}; payer: {getattr(a, "accept_error", None)}")

def t_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(strike_verifier=False, place_once=False, strike_cap_checker=0)), ("on", {})):
        P = default_params(**kw)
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
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_placeonce, t_late, t_stall, t_many, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
if not ONLY:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"test": "gapA_checker_strike_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
