import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import pools
from ecash2.core import (Lab, Params, Refused, seed_preset, default_params, acceptance_ok,
                         signer_places, verifier_places)
from ecash2.pools import TierPools
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
                   "gapA_nested_default_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
OFF = dict(tier_nested=False, committee_share_small=False)
SEATS = 480

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def world(seed=44, **kw):
    P = default_params(call_timeout=60.0, epoch_seconds=60.0, **kw)
    lab = Lab(P, seats=SEATS, seed=seed)
    tp = pools.lab_tiers(lab)
    return P, lab, tp

def table(P, lab, head):
    return set(signer_places(P, lab.roster, head)) | set(verifier_places(P, lab.roster, head))

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_on_with_tier_pools", D.tier_nested is True and D.committee_share_small is True and
          D.tier_pools is True)
    check("params.off_unchanged", P0.tier_nested is False and P0.committee_share_small is False)
    E = default_params(**OFF)
    check("params.earlier_intro126_by_override", E.tier_nested is False and E.committee_share_small is False and
          E.tier_pools is True and E.node_cons_by_tier is True)
    F = default_params(tier_pools=False)
    check("params.tier_pools_off_leaves_them_off", not (F.tier_nested or F.committee_share_small or
                                                        F.node_cons_by_tier))
    bad = []
    for nm in ("tier_nested", "committee_share_small"):
        try:
            default_params(tier_pools=False, **{nm: True})
            bad.append((nm, "not refused"))
        except ValueError as e:
            if nm not in str(e):
                bad.append((nm, str(e)))
    check("params.needs_tier_pools", not bad, bad)

    g = seed_preset("intro126", tier_pools=False, miss_reports=False, miss_tally=False)
    check("params.miss_per_seat_follows_miss_reports", "miss_per_seat" not in g or g["miss_per_seat"] is False, g.get(
        "miss_per_seat"))

def t_layout():
    P, lab, tp = world()
    e = lab.roster.current()
    lay = tp.layout(lab.roster, e)
    names = [lv.name for lv in tp.levels]
    own = {t: {s for s, (u, _) in lay["seat"].items() if u == t} for t in names}
    ok, det = True, {}
    for i, t in enumerate(names):
        held = set().union(*lay["pools"][t]) if lay["pools"][t] else set()
        want = set().union(*(own[u] for u in names[i:]))
        det[t] = (len(lay["pools"][t]), len(held), len(want))
        ok = ok and held == want
    check("layout.tier_pools_hold_own_and_higher", ok and names == ["coin", "banknote", "wire"], det)
    check("layout.top_tier_only_its_own", set().union(*lay["pools"]["wire"]) == own["wire"])
    P2, lab2, tp2 = world(**OFF)
    lay2 = tp2.layout(lab2.roster, lab2.roster.current())
    check("layout.own_tier_unchanged", {s: t for s, (t, _) in lay["seat"].items()} ==
          {s: t for s, (t, _) in lay2["seat"].items()})
    tp3 = TierPools(default_params(**OFF), list(tp.levels), committee_size=pools.LAB_COMMITTEE,
                    default_tier=pools.LAB_DEFAULT_TIER)
    cs, cs3 = tp.committees(lab.roster, e), tp3.committees(lab.roster, e)
    check("layout.committees_unchanged_by_nesting", cs == cs3, {k: len(v) for k, v in cs.items()})

def t_pay():
    P, lab, tp = world()
    e = lab.roster.current()
    lay = tp.layout(lab.roster, e)
    a, b = lab.open_account("a", 90_000_000), lab.open_account("b", 0)
    ta = table(P, lab, a.head)
    inside = [i for i, p in enumerate(lay["pools"]["banknote"]) if ta <= p]
    tiers = {lay["seat"][s][0] for s in ta}
    check("pay.table_inside_one_banknote_pool", len(inside) >= 1 and len(ta) == P.m + P.v, (inside, len(ta)))
    check("pay.no_lower_tier_seat", "coin" not in tiers, sorted(tiers))
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("pay.paid_and_folded", acceptance_ok(P, lab.roster, c2) is None)
    w = lab.open_account("c", 50_000_000, tier="coin")
    tw = table(P, lab, w.head)
    tt = {lay["seat"][s][0] for s in tw}
    check("pay.coin_table_may_hold_higher_seats", tt <= {"coin", "banknote", "wire"} and
          any(tw <= p for p in lay["pools"]["coin"]), sorted(tt))

def t_small():

    out = {}
    for arm, kw in (("off", OFF), ("on", {})):
        P = default_params(call_timeout=60.0, epoch_seconds=60.0, **kw)
        lab = Lab(P, seats=SEATS, seed=45)
        lv = pools.lab_tier_levels(lab)
        r = lab.roster
        top = lv[-1]
        for c in lab.checkers:
            r.stake[c.seat] = -(-top.min_stake // 1_000_000) * 1_000_000
        r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                    P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                    P.fixes["sign_key_unique"])
        TierPools(P, lv, committee_size=pools.LAB_COMMITTEE, default_tier=pools.LAB_DEFAULT_TIER).attach(r)
        try:
            a = lab.open_account("s", 50_000_000, tier="coin")
            t = table(P, lab, a.head)
            out[arm] = ("drawn", len(t))
            if arm == "on":
                b = lab.open_account("t", 0, tier="coin")
                c = a.pay([{"payee": b.account, "amount": 1_000}])
                c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
                out["paid"] = acceptance_ok(P, lab.roster, c2) is None
        except Refused as x:
            out[arm] = ("refused", str(x)[:80])
    check("small.off_refused_on_pays", out.get("off", ("",))[0] == "refused" and out.get("on", ("",))[0] == "drawn"
          and out.get("paid") is True, out)

def t_share():
    P, lab, tp = world()
    r, e = lab.roster, lab.roster.current()
    lv = list(tp.levels)
    a = TierPools(default_params(), lv, committee_size=pools.LAB_COMMITTEE).attach(r)
    b = TierPools(default_params(committee_share_small=False), lv, committee_size=pools.LAB_COMMITTEE)
    ca, cb = a.committees(r, e), b.committees(r, e)
    check("share.enough_seats_same_draw", ca == cb and a.counts.get("shared", 0) == 0,
          {k: len(v) for k, v in ca.items()})

    big = 100
    a = TierPools(default_params(), lv, committee_size=big)
    b = TierPools(default_params(committee_share_small=False), lv, committee_size=big)
    a.attach(r)
    ca = a.committees(r, e)
    b.attach(r)
    cb = b.committees(r, e)
    short_off = [k for k in cb if len(cb[k]) < big]
    short_on = [k for k in ca if len(ca[k]) < big]
    shared = a.counts.get("shared", 0)
    want = sum(big - len(cb[k]) for k in short_off)
    check("share.off_short_on_filled", short_off and not short_on and shared == want,
          {"short_off": {k: len(cb[k]) for k in short_off}, "shared_on": shared})
    check("share.on_free_seats_first", all(set(cb[k]) <= set(ca[k]) for k in cb))
    lab.roster.tier_pools = tp

def t_intro126_latency(n=N):
    arms = {}
    for arm, kw in (("off", OFF), ("on", {})):
        P, lab, tp = world(seed=51, **kw)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp_, tf = {"off": [], "on": []}, {"off": [], "on": []}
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
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_layout, t_pay, t_small, t_share, t_intro126_latency):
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
    json.dump({"test": "gapA_nested_default_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process; lab tier layout ASSUMED", "internal": True}, fh,
              indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
