import dataclasses
import json
import math
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, acceptance_ok, default_params, stake_share
from ecash2 import epochcover, pools

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapC", "epoch_cover_test.json")
SEATS = 480

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        default_params(**kw)
        return False
    except ValueError:
        return True

def t_params():
    check("params.off_in_Params", Params().stake_epoch_cover is False)
    check("params.off_in_intro126", default_params().stake_epoch_cover is False)
    check("params.needs_tier_pools", refused(tier_pools=False, stake_epoch_cover=True))
    check("params.needs_timed_epochs", refused(tier_pools=True, stake_epoch_cover=True, epoch_seconds=0.0))
    check("params.bad_tail_refused", refused(cover_tail=0.0) and refused(cover_tail=1.0))
    check("params.bad_rate_refused", refused(cover_rates=(("coin", -1.0),)) and refused(cover_rates=(("coin", True),)))
    P = default_params(tier_pools=True, stake_epoch_cover=True, call_timeout=60.0, epoch_seconds=60.0)
    check("params.on_with_tier_pools", P.stake_epoch_cover)

def brute(n, p, eps):
    pm = [math.comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(n + 1)]
    for k in range(n + 1):
        if sum(pm[k + 1:]) <= eps:
            return k

def t_bound():
    ok = all(epochcover.tail_bound(n, p, eps) == brute(n, p, eps)
             for n in (1, 5, 40, 120) for p in (0.05, 0.5, 0.8) for eps in (1e-2, 1e-6, 1e-9))
    check("bound.exact_on_small_cases", ok)
    check("bound.edges", (epochcover.tail_bound(0, 0.5, 1e-9), epochcover.tail_bound(9, 1.0, 1e-9),
                          epochcover.tail_bound(9, 0.0, 1e-9)) == (0, 9, 0))
    P = default_params(tier_pools=True, stake_epoch_cover=True, call_timeout=30.0, epoch_seconds=60.0)
    Q = dataclasses.replace(P, epoch_seconds=30.0)
    a, b = epochcover.juries_bound(P, "coin", 160), epochcover.juries_bound(Q, "coin", 160)
    check("bound.shorter_epoch_fewer_juries", b < a, (a, b))
    R = dataclasses.replace(P, cover_rates=(("coin", 1.0), ("banknote", 1.0), ("wire", 0.1)))
    check("bound.lower_rate_fewer_juries", epochcover.juries_bound(R, "coin", 160) < a)

    S = dataclasses.replace(P, cover_tail=1e-2)
    k = epochcover.juries_bound(S, "coin", 160)
    rng, over, trials = random.Random(7), 0, 2000
    for _ in range(trials):
        cnt = sum(1 for _ in range(120) if rng.random() < P.m / 160)
        over += cnt > k
    check("bound.simulated_draws_within_tail", over / trials <= 0.02, (k, over, trials))

def t_cover():
    P = default_params(tier_pools=True, stake_epoch_cover=True, call_timeout=60.0, epoch_seconds=60.0,
                       tier_nested=False)
    lv = pools.lab_levels(P)
    need = epochcover.cover_need(P, lv, 160)
    sh = stake_share(P)
    exp = {x.name: int(math.ceil(sh * x.cap * epochcover.juries_bound(P, x.name, 160))) for x in lv}
    check("cover.share_x_cap_x_juries", need == exp, (need, exp))
    N = dataclasses.replace(P, tier_nested=True)
    nn = epochcover.cover_need(N, lv, 160)
    acc, ok = 0, True
    for x in sorted(lv, key=lambda y: y.min_stake):
        acc += x.cap * epochcover.juries_bound(P, x.name, 160)
        ok = ok and nn[x.name] == int(math.ceil(sh * acc))
    check("cover.nested_sums_lower_tiers", ok and nn["wire"] > need["wire"], (nn, need))

    t = "banknote"
    k = epochcover.juries_bound(P, t, 160)
    cap = [x for x in lv if x.name == t][0].cap
    check("cover.k_bad_transfers_covered", need[t] >= sh * k * cap and need[t] > [x for x in lv if x.name == t][0]
          .min_stake, (need[t], k, cap))

def world(on=True, seed=44, restake=True):
    P = default_params(tier_pools=True, stake_epoch_cover=on, call_timeout=60.0, epoch_seconds=60.0)
    lab = Lab(P, seats=SEATS, seed=seed)
    tp = pools.lab_tiers(lab)
    if on and restake:
        epochcover.restake_lab(lab)
    return P, lab, tp

def seats_of(tp, lab, e, tier):
    return sorted(s for s, (t, _) in tp.layout(lab.roster, e)["seat"].items() if t == tier)

def t_lab():

    P, lab, tp = world(True, restake=False)
    e = lab.roster.current()
    sizes = [len(seats_of(tp, lab, e, t)) for t in ("coin", "banknote", "wire")]
    kept = [k for k in tp.cover.kept if k["epoch"] == e]
    check("lab.at_minimum_kept_pool_logged", sizes == [160, 160, 160] and len(kept) == 3 and
          all(k["to"] < k["cover"] for k in kept), (sizes, kept))

    P, lab, tp = world(True)
    r = lab.roster
    e = r.current()
    sizes = [len(seats_of(tp, lab, e, t)) for t in ("coin", "banknote", "wire")]
    check("lab.restaked_three_tiers_160_each", sizes == [160, 160, 160], sizes)
    check("lab.restaked_nothing_held_back", not [k for k in tp.cover.kept if k["epoch"] == e], tp.cover.kept[-3:])
    th = tp.cover.thresholds(r, e, {x.name: x.min_stake for x in tp.levels})
    check("lab.threshold_is_cover", all(th[x.name] >= tp.cover.need[x.name] for x in tp.levels), th)

    bn = seats_of(tp, lab, e, "banknote")
    s0 = bn[0]
    r.stake[s0] = tp.level("banknote").min_stake + 1_000_000
    lab.tick()
    e2 = r.current()
    check("lab.under_cover_leaves_tier", tp.tier_of_seat(r, e2, s0) != "banknote", tp.tier_of_seat(r, e2, s0))
    r.stake[s0] = r.stake[bn[1]]
    lab.tick()

    a, b = lab.open_account("ca", 900_000_000), lab.open_account("cb", 0)

    def lock_all(lab_):
        now = lab_.roster.current()
        for c in lab_.checkers:
            c.open[b"filler:" + c.seat.encode()] = (10 ** 15, now + lab_.P.fold_window)

    lock_all(lab)
    t0 = time.time()
    try:
        c = a.pay([{"payee": b.account, "amount": 5_000_000}])
        ok = acceptance_ok(P, r, c) is None
    except Exception as x:
        ok, c = repr(x), None
    check("lab.cover_signs_with_stake_locked", ok is True, (ok, round(time.time() - t0, 1)))
    if c is not None:
        c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
        check("lab.fold_accepted", acceptance_ok(P, r, c2) is None)
    P2, lab2, tp2 = world(False)
    a2, b2 = lab2.open_account("ca", 900_000_000), lab2.open_account("cb", 0)
    lock_all(lab2)
    t0 = time.time()
    try:
        c3 = a2.pay([{"payee": b2.account, "amount": 5_000_000}])
        refused_ = acceptance_ok(P2, lab2.roster, c3) is not None
    except Exception as x:
        refused_ = True
        c3 = repr(x)
    check("lab.lock_refuses_with_stake_locked_switch_off", refused_, (str(c3)[:120], round(time.time() - t0, 1)))

def t_off():
    P, lab, tp = world(False)
    e = lab.roster.current()
    before = {s: t for s, (t, _) in tp.layout(lab.roster, e)["seat"].items()}
    lab.tick()
    after = {s: t for s, (t, _) in tp.layout(lab.roster, lab.roster.current())["seat"].items()}
    check("off.no_cover_attached", tp.cover is None)
    check("off.layout_as_before", before == after)

def t_latency(n):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P, lab, tp = world(on, seed=45)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp_, tf = {"off": [], "on": []}, {"off": [], "on": []}
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            lab.tick()
            if i >= 1:
                tp_[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": round(statistics.median(tp_[arm]), 4),
                 "fold_median_s": round(statistics.median(tf[arm]), 4)} for arm in tp_}
    out["ratio_pay"] = round(out["on"]["pay_median_s"] / out["off"]["pay_median_s"], 3)
    out["ratio_fold"] = round(out["on"]["fold_median_s"] / out["off"]["fold_median_s"], 3)
    out["n_an_arm"] = n
    print(json.dumps(out), flush=True)
    check("latency.within_10pct", out["ratio_pay"] <= 1.10 and out["ratio_fold"] <= 1.10, out)
    return out

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    for f in (t_params, t_bound, t_cover, t_lab, t_off):
        try:
            f()
        except Exception as x:
            import traceback
            traceback.print_exc()
            check(f.__name__ + ".ran", False, repr(x))
    lat = t_latency(n) if n > 0 else None
    ok = sum(r["pass"] for r in RES)
    out = {"pass": ok, "of": len(RES), "seconds": round(time.time() - T0, 1), "latency": lat, "seats": SEATS,
           "basis": "MEASURED, one process on the 2-core cloud container; lab layout and cover_rates ASSUMED",
           "checks": RES}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"{ok} of {len(RES)} passed", flush=True)
    sys.exit(0 if ok == len(RES) else 1)
