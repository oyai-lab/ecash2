import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Refused, acceptance_ok, default_params
from ecash2 import pools, stakeadapt

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapC", "stake_adapt_test.json")
SEATS = 480

def near(a, b):
    return abs(a - b) <= 1

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_policy():
    P = default_params()
    f = lambda cur, b, fl=10: stakeadapt.next_min("half", cur, b, fl, P)
    check("policy.at_target_stays", f(100, 0.5) == 100, f(100, 0.5))
    check("policy.busy_rises_in_proportion", f(100, 0.6) == 120, f(100, 0.6))
    check("policy.rise_capped_50pct", f(100, 2.0) == 150, f(100, 2.0))
    check("policy.fall_capped_10pct", f(100, 0.0) == 90, f(100, 0.0))
    check("policy.never_under_floor", f(100, 0.0, 95) == 95, f(100, 0.0, 95))
    try:
        stakeadapt.next_min("nosuch", 100, 0.5, 10, P)
        check("policy.unknown_refused", False)
    except ValueError:
        check("policy.unknown_refused", True)
    stakeadapt.register("flat_test", lambda cur, b, fl, P: cur)
    check("policy.pluggable", stakeadapt.next_min("flat_test", 100, 2.0, 10, P) == 100)
    check("policy.pluggable_floor_binds", stakeadapt.next_min("flat_test", 5, 2.0, 10, P) == 10)

def t_busiest():
    n = 9
    honest = [0.2, 0.3, 0.3, 0.4, 0.4, 0.5, 0.6]
    up = stakeadapt.busiest(honest + [9.0, 9.0], n)
    check("busiest.two_liars_cannot_raise_past_honest_max", up <= max(honest), up)
    down = stakeadapt.busiest([0.0, 0.0] + honest, n)
    check("busiest.two_liars_cannot_lower_under_third_honest", down >= sorted(honest, reverse=True)[2], down)
    check("busiest.max_rank_is_highest", stakeadapt.busiest(honest + [9.0], n, "max") == 9.0)
    check("busiest.quorum_two_thirds", (stakeadapt.quorum(160), stakeadapt.quorum(9), stakeadapt.quorum(3))
          == (107, 6, 2), (stakeadapt.quorum(160), stakeadapt.quorum(9)))

class _Stub:

    def __init__(self, P):
        self.levels = [pools.Level("coin", 100, 1), pools.Level("banknote", 1000, 1)]
        self._seats = {f"c{i}": ("coin", 0) for i in range(9)}
        self._seats.update({f"b{i}": ("banknote", 0) for i in range(9)})

    def layout(self, roster, e):
        return {"seat": self._seats}

def t_order():
    P = default_params(tier_pools=True, stake_adapt=True)
    ad = stakeadapt.Adapter(P, _Stub(P))
    for e in range(8):
        for i in range(9):
            ad.take_report({"node": f"c{i}", "epoch": e, "use": 5.0})
            ad.take_report({"node": f"b{i}", "epoch": e, "use": 0.0})
        ad.adapt(None, e)
    c, b = ad.minimum(8, "coin"), ad.minimum(8, "banknote")
    check("order.coin_rose_past_banknote_floor", c > 1000, c)
    check("order.banknote_kept_at_or_over_coin", b >= c, (c, b))
    ad2 = stakeadapt.Adapter(P, _Stub(P))
    check("order.report_repeat_not_counted",
          ad2.take_report({"node": "c0", "epoch": 0, "use": 1.0}) and
          not ad2.take_report({"node": "c0", "epoch": 0, "use": 0.0}) and ad2.reports[0]["c0"] == 1.0)
    for bad in ({"node": "c0", "epoch": "x", "use": 1}, {"node": "c1", "epoch": 0, "use": -1},
                {"node": "c2", "epoch": 0, "use": float("nan")}, "nothing"):
        try:
            ad2.take_report(bad)
            check("order.malformed_report_refused", False, bad)
            break
        except Refused:
            pass
    else:
        check("order.malformed_report_refused", True)

def world(on=True, seed=44):
    P = default_params(tier_pools=True, stake_adapt=on, call_timeout=60.0, epoch_seconds=60.0)
    lab = Lab(P, seats=SEATS, seed=seed)
    tp = pools.lab_tiers(lab)
    return P, lab, tp

def seats_of(tp, lab, e, tier):
    return sorted(s for s, (t, _) in tp.layout(lab.roster, e)["seat"].items() if t == tier)

def t_lab(P, lab, tp):
    r = lab.roster
    e = r.current()
    bn = seats_of(tp, lab, e, "banknote")
    floor = tp.level("banknote").min_stake
    check("lab.three_tiers_160_each", [len(seats_of(tp, lab, e, t)) for t in ("coin", "banknote", "wire")]
          == [160, 160, 160])

    rep = [{"node": s, "epoch": e, "use": 0.9} for s in bn[:106]]
    out = lab.stake_adapt_epoch(e, rep)
    check("lab.under_two_thirds_held", out["banknote"]["to"] == floor and out["banknote"]["inputs"] == 106,
          out["banknote"])
    check("lab.coin_no_reports_held", out["coin"]["to"] == tp.level("coin").min_stake, out["coin"])

    ad = tp.adapter
    ad.reports.pop(e, None)
    rep = [{"node": s, "epoch": e, "use": 0.6} for s in bn[:107]]
    out = lab.stake_adapt_epoch(e, rep)
    check("lab.two_thirds_moves", near(out["banknote"]["to"], floor * 6 / 5), out["banknote"])

    ad.reports.pop(e, None)
    rep = [{"node": s, "epoch": e, "use": 5.0} for s in bn[:53]] + \
          [{"node": s, "epoch": e, "use": 0.2} for s in bn[53:]]
    out = lab.stake_adapt_epoch(e, rep)
    check("lab.liars_under_third_cannot_raise", out["banknote"]["busiest"] == 0.2 and
          out["banknote"]["to"] == max(floor, int(floor * 0.9)), out["banknote"])
    ad.reports.pop(e, None)
    rep = [{"node": s, "epoch": e, "use": 0.0} for s in bn[:53]] + \
          [{"node": s, "epoch": e, "use": 0.9} for s in bn[53:]]
    out = lab.stake_adapt_epoch(e, rep)
    check("lab.liars_under_third_cannot_hold_back_a_raise", out["banknote"]["busiest"] == 0.9 and
          near(out["banknote"]["to"], floor * 3 / 2), out["banknote"])

    ad.reports.pop(e, None)
    co = seats_of(tp, lab, e, "coin")
    rep = [{"node": s, "epoch": e, "use": 0.9} for s in co] + [{"node": s, "epoch": e + 1, "use": 0.9} for s in bn]
    out = lab.stake_adapt_epoch(e, rep)
    check("lab.other_tier_or_epoch_not_counted", out["banknote"]["inputs"] == 0 and out["banknote"]["to"] == floor,
          out["banknote"])

    ad.reports.pop(e, None)
    wi = seats_of(tp, lab, e, "wire")
    st = r.stake[wi[0]]
    m = r.wire_jury["m"]
    from ecash2 import wirejury
    k = wirejury.overlap(m)
    amt = int(st * 0.8) * k
    recs = [{"wire": {"rail": "ACH", "ext_id": "T1", "amount": amt, "epoch": e}, "quorum": {s: "x" for s in wi}},
            {"wire": {"rail": "ACH", "ext_id": "T1", "amount": amt, "epoch": e}, "quorum": {s: "x" for s in wi}},
            {"wire": {"rail": "ACH", "ext_id": "T2", "amount": amt, "epoch": e - 1}, "quorum": {s: "x" for s in wi}}]
    lab.__dict__["wire_log"] = list(lab.__dict__.get("wire_log", [])) + recs
    out = lab.stake_adapt_epoch(e, [])
    wfl = tp.level("wire").min_stake
    b = out["wire"]["busiest"]
    check("lab.wire_from_records_once_own_epoch", 0.79 < b < 0.81 and out["wire"]["source"] == "records" and
          out["wire"]["inputs"] == 160, out["wire"])
    check("lab.wire_busy_raises", near(out["wire"]["to"], wfl * min(b / 0.5, 1.5)), out["wire"])

    ad.reports.pop(e, None)
    a, bw = lab.open_account("ga", 900_000_000), lab.open_account("gb", 0)
    c = a.pay([{"payee": bw.account, "amount": 500_000_000}])
    got = lab.stake_adapt_epoch(e)
    used = sorted(set(ad.reports[e].values()))
    check("lab.honest_reports_from_locked_stake", got["banknote"]["inputs"] == 160 and max(used) > 0 and
          min(used) == 0.0, used[:3] + used[-3:])
    return c, a, bw

def t_topup(P, lab, tp, c, a, bw):
    r = lab.roster
    e = r.current()
    bn = seats_of(tp, lab, e, "banknote")
    ad = tp.adapter
    ad.reports.pop(e, None)
    lab.__dict__["wire_log"] = []
    out = lab.stake_adapt_epoch(e, [{"node": s, "epoch": e, "use": 1.0} for s in bn])
    new = out["banknote"]["to"]
    check("topup.raise_set_for_next_epoch", near(new, tp.level("banknote").min_stake * 3 / 2), out["banknote"])
    half = bn[:80]
    for s in half:
        r.stake[s] = new
    stay = []
    for i in range(P.stake_topup_epochs + 1):
        lab.tick()
        stay.append(sum(tp.tier_of_seat(r, r.current(), s) == "banknote" for s in bn))
    k = P.stake_topup_epochs
    check("topup.seated_nodes_keep_tier_for_topup_time", stay[:k] == [160] * k, stay)

    check("topup.keep_pool_holds_raise_back", stay[k] == 160 and tp.adapter.kept and
          tp.adapter.kept[-1]["tier"] == "banknote" and tp.adapter.kept[-1]["to"] < new, (stay, tp.adapter.kept[-1:]))
    check("topup.keep_pool_threshold_not_under_floor", tp.adapter.kept[-1]["to"] >= tp.level("banknote").min_stake)
    P.stake_keep_pool = False
    lab.tick()
    stay.append(sum(tp.tier_of_seat(r, r.current(), s) == "banknote" for s in bn))
    check("topup.after_topup_time_only_those_who_topped_up", stay[-1] == 80, stay)
    ok_set = {s for s in bn if tp.tier_of_seat(r, r.current(), s) == "banknote"} == set(half)
    check("topup.the_ones_who_topped_up", ok_set)

    bp = tp.layout(r, r.current())["pools"]["banknote"]
    check("topup.short_tier_pool_as_the_pool_rule_says", (bp != []) if getattr(P, "tier_nested", False) else
          (bp == []), (getattr(P, "tier_nested", False), [len(x) for x in bp]))

    for s in bn[80:]:
        r.stake[s] = new
    P.stake_keep_pool = True
    lab.tick()
    check("topup.pool_back_when_all_topped_up", len(seats_of(tp, lab, r.current(), "banknote")) == 160)
    check("topup.minimum_in_force", tp.adapter.binding(r.current(), "banknote") == new)
    c3 = a.pay([{"payee": bw.account, "amount": 1_000_000}])
    check("topup.pay_after_raise_accepted", acceptance_ok(P, r, c3) is None)
    c4 = bw.pay([], [{"kind": "credit", "cert_obj": c3, "out": 0}])
    check("topup.fold_after_raise_accepted", acceptance_ok(P, r, c4) is None)

def t_off():
    P, lab, tp = world(False)
    e = lab.roster.current()
    before = {s: t for s, (t, _) in tp.layout(lab.roster, e)["seat"].items()}
    out = lab.stake_adapt_epoch(e, [{"node": s, "epoch": e, "use": 5.0} for s in before])
    check("off.nothing_done", out == {} and tp.adapter is None, out)
    lab.tick()
    after = {s: t for s, (t, _) in tp.layout(lab.roster, lab.roster.current())["seat"].items()}
    check("off.layout_as_before", before == after)
    return P, lab, tp

def t_latency(n):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P, lab, tp = world(on, seed=45)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp_, tf, ts = {"off": [], "on": []}, {"off": [], "on": []}, []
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
            if arm == "on":
                t = time.perf_counter()
                lab.stake_adapt_epoch()
                ts.append(time.perf_counter() - t)
                lab.tick()
            else:
                lab.tick()
            if i >= 1:
                tp_[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": round(statistics.median(tp_[arm]), 4),
                 "fold_median_s": round(statistics.median(tf[arm]), 4)} for arm in tp_}
    out["ratio_pay"] = round(out["on"]["pay_median_s"] / out["off"]["pay_median_s"], 3)
    out["ratio_fold"] = round(out["on"]["fold_median_s"] / out["off"]["fold_median_s"], 3)
    out["epoch_step_median_s"] = round(statistics.median(ts), 4)
    out["n_an_arm"] = n
    print(json.dumps(out), flush=True)
    check("latency.within_10pct", out["ratio_pay"] <= 1.10 and out["ratio_fold"] <= 1.10, out)
    return out

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    for f in (t_policy, t_busiest, t_order):
        try:
            f()
        except Exception as x:
            check(f.__name__ + ".ran", False, repr(x))
    try:
        P, lab, tp = world(True)
        got = t_lab(P, lab, tp)
        t_topup(P, lab, tp, *got)
    except Exception as x:
        import traceback
        traceback.print_exc()
        check("lab.ran", False, repr(x))
    try:
        t_off()
    except Exception as x:
        check("off.ran", False, repr(x))
    lat = t_latency(n)
    ok = sum(r["pass"] for r in RES)
    out = {"pass": ok, "of": len(RES), "seconds": round(time.time() - T0, 1), "latency": lat, "seats": SEATS,
           "basis": "MEASURED, one process on the 2-core cloud container; lab layout ASSUMED (pools.lab_tiers); "
                    "policy numbers ASSUMED",
           "env": {k: os.environ.get(k, "") for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}, "checks": RES}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"{ok} of {len(RES)} passed", flush=True)
    sys.exit(0 if ok == len(RES) else 1)
