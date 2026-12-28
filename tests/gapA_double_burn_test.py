import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import attacks as A
from ecash2.core import (Lab, Params, Refused, acceptance_ok, default_params, present_double,
                         ser)

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(HERE, "..", "results", "seed", "gapA_double_burn_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 6
CT = 25.0

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_on", D.double_sign_burn is True)
    check("params.off_unchanged", P0.double_sign_burn is False)
    check("params.earlier_intro126_by_override", default_params(double_sign_burn=False).double_sign_burn is False)
    try:
        Params(double_sign_burn=1)
        check("params.bool_only", False)
    except ValueError:
        check("params.bool_only", True)

def setup(**kw):
    P = default_params(call_timeout=CT, **kw)
    lab = A.lab_for(P)
    alice = lab.open_account("alice", 5_000_000)
    bob, carol = lab.open_account("bob", 0), lab.open_account("carol", 0)
    places, _ = A.shape(lab, alice, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    a = A.fork(alice, [{"payee": bob.account, "amount": 1_000_000}], skip_refusers=False)
    b = A.fork(alice, [{"payee": carol.account, "amount": 1_000_000}], avoid=honest)
    both = A.conflict_signers(P, lab.roster, a, b)
    bob.pay([], [lab.credit(a, 0)])
    return P, lab, bob, carol, a, b, both

def fold_second(lab, carol, b):
    t = time.perf_counter()
    try:
        carol.pay([], [lab.credit(b, 0)])
        return None, time.perf_counter() - t
    except (Refused, A.DoubleSpendCaught) as e:
        return e, time.perf_counter() - t

def t_burn():
    P, lab, bob, carol, a, b, both = setup()
    R = lab.roster
    others = {s: R.stake.get(s, 0) for s in R.stake if s not in both}
    before = sum(R.stake.get(s, 0) for s in both)
    e, dt = fold_second(lab, carol, b)
    TIMES["refusal_to_burn_s"] = round(dt, 3)
    check("burn.second_fold_refused", e is not None, getattr(e, "why", e))
    ev = getattr(e, "evidence", None)
    check("burn.refusal_carries_both_bodies", isinstance(ev, tuple) and ev[:1] == ("conflict",) and len(ev) == 3, type(ev))
    book = R.__dict__.get("double_burns", {})
    rec = next(iter(book.values()), None) if len(book) == 1 else None
    check("burn.one_record_for_the_head", rec is not None, len(book))
    named = rec["named"] if rec else []
    check("burn.named_exactly_the_double_signers", sorted(named) == sorted(both) and len(both) > 0,
          f"{len(named)} named, {len(both)} signed both")
    check("burn.their_stake_gone_and_tombstoned",
          all(R.stake.get(s, 0) == 0 and s in R.tombstoned for s in both) and before > 0,
          f"{before} units before, {sum(R.stake.get(s, 0) for s in both)} after")
    check("burn.burned_equals_their_stake", rec is not None and rec["burn"]["burned"] == before,
          rec and rec["burn"]["burned"])
    check("burn.other_seats_keep_their_stake", all(R.stake.get(s, 0) == v for s, v in others.items()), len(others))
    check("burn.first_payee_keeps_credit_second_gets_none", A.balance(bob) == 1_000_000 and A.balance(carol) == 0,
          (A.balance(bob), A.balance(carol)))
    check("burn.finder_is_a_verifier_that_held_the_first", rec is not None and rec["finder"] in lab.net.checkers,
          rec and rec["finder"])

    burned0 = R.burned
    again = present_double(P, R, a, b, finder="x")
    check("once.same_record_nothing_more_burned", again is rec and R.burned == burned0)
    e2, _ = fold_second(lab, carol, b)
    check("once.refused_again_nothing_more_burned", e2 is not None and R.burned == burned0)

def t_nobody_fresh():

    P, lab, bob, carol, a, b, both = setup()
    R = lab.roster
    b0 = R.burned
    r1 = present_double(P, R, ser(a.light()), a)
    r2 = present_double(P, R, b"{not json", b)
    check("nobody.fresh_lab_nothing_recorded", r1 is None and r2 is None and not R.__dict__.get("double_burns")
          and R.burned == b0)

def t_earlier():
    P, lab, bob, carol, a, b, both = setup(double_sign_burn=False)
    R = lab.roster
    before = sum(R.stake.get(s, 0) for s in both)
    e, _ = fold_second(lab, carol, b)
    check("earlier.refused_without_evidence", e is not None and getattr(e, "evidence", None) is None,
          getattr(e, "why", e))
    check("earlier.double_signers_keep_their_stake",
          before > 0 and sum(R.stake.get(s, 0) for s in both) == before and not R.__dict__.get("double_burns"),
          before)

def t_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(double_sign_burn=False)), ("on", {})):
        P = default_params(**kw)
        lab = Lab(P, seats=400, seed=51)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = {"off": [], "on": []}, {"off": [], "on": []}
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
for f in [g for g in (t_params, t_burn, t_nobody_fresh, t_earlier, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
if not ONLY:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"test": "gapA_double_burn_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
