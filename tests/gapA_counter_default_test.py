import dataclasses
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import core
from ecash2.core import (Lab, Params, Roster, acceptance_ok, default_params, seed_preset,
                         named_signer_places)
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_counter_default_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 4
OFF = dict(counter_draw=False, pool_inside=False)
ON = dict(counter_draw=True, pool_inside=True)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_off_until_108c", D.counter_draw is False and D.pool_inside is False and D.tier_pools is True)
    check("params.off_in_Params", P0.counter_draw is False and P0.pool_inside is False)
    E = default_params(**ON)
    check("params.counter_draw_by_override", E.counter_draw is True and E.pool_inside is True)
    T = Params(**seed_preset("intro126", tier_pools=False, counter_draw=True))
    check("params.tier_pools_off_leaves_pool_inside_off", T.pool_inside is False and T.counter_draw is True)
    try:
        Params(counter_draw=1)
        check("params.non_bool_refused", False, "accepted")
    except ValueError as e:
        check("params.non_bool_refused", "counter_draw" in str(e), e)

def t_lab():
    check("lab.default_roster_counter_off", Lab(default_params(), seats=300, seed=3).roster.counter_draw is False)
    check("lab.override_roster_counter_on", Lab(default_params(**ON), seats=300, seed=3).roster.counter_draw is True)
    check("lab.Params_roster_counter_off", Lab(Params(), seats=40, seed=3).roster.counter_draw is False)

class _Spy:

    def __init__(self):
        self.ranked, self.within = 0, 0
        self._draw, self._within = Roster.draw, Roster._ranked_within
        spy = self

        def draw(r, *a, **k):
            if not r.counter_draw:
                spy.ranked += 1
            return spy._draw(r, *a, **k)

        def within(r, *a, **k):
            spy.within += 1
            return spy._within(r, *a, **k)
        Roster.draw, Roster._ranked_within = draw, within

    def close(self):
        Roster.draw, Roster._ranked_within = self._draw, self._within

def pay_fold(P, seats=400, seed=21):
    lab = Lab(P, seats=seats, seed=seed)
    a, b = lab.open_account("a", 10_000_000), lab.open_account("b", 0)
    lab.roster._ranked.clear()
    c = a.pay([{"payee": b.account, "amount": 10_000}])
    w1 = acceptance_ok(P, lab.roster, c)
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    return w1, acceptance_ok(P, lab.roster, c2)

def t_path():
    for name, P in (("on", default_params(**ON)), ("control_off", default_params())):
        spy = _Spy()
        try:
            w1, w2 = pay_fold(P)
        finally:
            spy.close()
        if name == "on":
            check("path.on_no_ranked_draw", spy.ranked == 0 and spy.within == 0 and w1 is None and w2 is None,
                  f"ranked {spy.ranked}, pool rankings {spy.within}; pay {w1}; fold {w2}")
        else:
            check("path.control_off_ranks", spy.ranked + spy.within > 0 and w1 is None and w2 is None,
                  f"ranked {spy.ranked}, pool rankings {spy.within}")

def t_work():
    out = {}
    for name, P in (("on", default_params(**ON)), ("off", default_params())):
        lab = Lab(P, seats=400, seed=5)
        a = lab.open_account("a", 10_000_000)
        r = lab.roster
        seed = core.head_seed(P, a.head, r)
        _, _, pool = r.tier_pools.pool_for(P, r, a.head, a.head["epoch"], seed,
                                           core.lot_bound(P, r, a.head) if P.pool_by_lot else None)
        r._ranked.clear()
        n, H0 = [0], core.H

        def H(*x):
            n[0] += 1
            return H0(*x)
        core.H = H
        try:
            places = named_signer_places(P, r, dict(a.head, index=a.head["index"] + 1))
        finally:
            core.H = H0
        out[name] = {"hashes": n[0], "pool": len(pool), "places": len(places)}
    TIMES["work_one_table_lab_400"] = out
    m = default_params().m + default_params().v
    check("work.lab_on_no_more_than_off", out["on"]["hashes"] <= out["off"]["hashes"], out)

    big = {}
    for name, ctr in (("on", True), ("off", False)):
        R = Roster()
        R.epochs = [{f"s{i:05d}": "00" for i in range(20_000)}]
        R.counter_draw = ctr
        within = frozenset(f"s{i:05d}" for i in range(0, 20_000, 4))
        n, H0 = [0], core.H

        def H(*x):
            n[0] += 1
            return H0(*x)
        core.H = H
        try:
            it = R.draw_iter("signers", b"head", 0)
            got = [next(it) for _ in range(m)]
            roster_h, n[0] = n[0], 0
            it = R.draw_iter("signers", b"head", 0, within=within, inside=ctr)
            got_in = [next(it) for _ in range(m)]
            pool_h = n[0]
        finally:
            core.H = H0
        big[name] = {"roster_hashes": roster_h, "pool_hashes": pool_h, "places": len(got), "in_pool": len(got_in),
                     "pool_ok": all(s in within for s in got_in)}
    TIMES["work_160_places_20000_seats"] = big
    check("work.on_one_hash_a_place", big["on"]["roster_hashes"] == m and big["on"]["pool_hashes"] == m
          and big["on"]["pool_ok"], big)
    check("work.off_one_hash_a_seat", big["off"]["roster_hashes"] >= 20_000 and big["off"]["pool_hashes"] >= 5_000
          and big["off"]["pool_ok"], big)

def t_pay():
    w1, w2 = pay_fold(default_params())
    check("pay.default_pays_and_folds", w1 is None and w2 is None, (w1, w2))
    w1, w2 = pay_fold(default_params(**ON))
    check("pay.counter_on_pays_and_folds", w1 is None and w2 is None, (w1, w2))
    w1, w2 = pay_fold(Params(**seed_preset("intro126", tier_pools=False, counter_draw=True)), seats=400)
    check("pay.tier_pools_off_pays_and_folds", w1 is None and w2 is None, (w1, w2))

def t_same():
    P = default_params(**ON)
    lab = Lab(P, seats=400, seed=9)
    a = lab.open_account("a", 10_000_000)
    r = lab.roster
    t1 = [tuple(named_signer_places(P, r, dict(a.head, index=a.head["index"] + j))) for j in range(6)]
    r2 = Roster()
    r2.__dict__.update({k: v for k, v in r.__dict__.items() if k not in ("_ranked", "lock")})
    r2._ranked = {}
    t2 = [tuple(named_signer_places(P, r2, dict(a.head, index=a.head["index"] + j))) for j in range(6)]
    check("same.two_rosters_one_table", t1 == t2 and all(len(t) for t in t1), f"6 slots, {len(t1[0])} places each")

def t_latency(n=N):
    arms = {}
    for arm, P in (("off", default_params()), ("on", default_params(**ON))):
        lab = Lab(P, seats=400, seed=41)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp_, tf = ({"off": [], "on": []} for _ in range(2))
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
                tp_[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": statistics.median(tp_[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp_}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_lab, t_path, t_work, t_pay, t_same, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".ran", False, repr(e))
n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as fh:
    json.dump({"test": "gapA_counter_default_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process; lab tier layout and seat counts ASSUMED",
               "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
