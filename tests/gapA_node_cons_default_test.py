import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally
from ecash2.core import Lab, Params, seed_preset, default_params, acceptance_ok
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
                   "gapA_node_cons_default_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
OFF = dict(node_cons_by_tier=False)
SEATS = 300

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_on_with_tier_pools", D.node_cons_by_tier is True and D.tier_pools is True)
    check("params.off_unchanged", P0.node_cons_by_tier is False)
    E = default_params(**OFF)
    check("params.earlier_intro126_by_override", E.node_cons_by_tier is False and E.tier_pools is True)
    try:
        default_params(tier_pools=False, node_cons_by_tier=True)
        check("params.needs_tier_pools", False, "not refused")
    except ValueError as e:
        check("params.needs_tier_pools", "node_cons_by_tier" in str(e), e)
    check("params.tier_pools_off_leaves_it_off", default_params(tier_pools=False).node_cons_by_tier is False and
          Params(**seed_preset("intro126", tier_pools=False)).node_cons_by_tier is False)

def lab_on(seed=71, seats=SEATS):
    P = default_params()
    lab = Lab(P, seats=seats, seed=seed)
    return P, lab

def t_layout():
    D = default_params()
    P, lab = lab_on(seats=2 * (D.m + D.v) + 20)
    r = lab.roster
    tp = getattr(r, "tier_pools", None)
    e = r.current()
    cs = tp.committees(r, e) if tp is not None else {}
    seat_t = {s: t for s, (t, _) in tp.layout(r, e)["seat"].items()} if tp is not None else {}
    names = sorted(k for k in cs if k.startswith("node"))
    tiers = sorted({k.split(":")[1] for k in names if k.count(":") == 2})
    own = all(seat_t.get(s) == k.split(":")[1] for k in names if k.count(":") == 2 for s in cs[k])
    allm = [s for k in names for s in cs[k]]
    check("layout.node_consensus_per_tier_own_seats", tp is not None and names and "node" not in names and own and
          len(allm) == len(set(allm)),
          {k: len(cs[k]) for k in names})
    check("layout.two_tiers_two_consensuses", len(tiers) >= 2, tiers)
    check("layout.parts_a_tier", all(sum(1 for k in names if k.startswith(f"node:{t}:")) == P.tally_consensuses
                                     for t in tiers), (tiers, P.tally_consensuses))
    lv = [x.name for x in tp.levels]
    ok = all(misstally.consensus_of(P, r, e, s) // P.tally_consensuses == lv.index(t) for s, t in seat_t.items())
    check("route.each_seat_to_own_tier", ok and seat_t, f"{len(seat_t)} seats in {len(lv)} tiers")

def t_proven():
    P, lab = lab_on(seed=73)
    heads = []
    for i in range(6):
        a = lab.open_account(f"p{i}", 2_000_000)
        if "round" in a.head:
            lab.roster.slot_wait(a.head["round"] + 1)
        heads.append(a.head)
    pool = [c.seat for c in lab.checkers]
    x = max(pool, key=lambda s: sum(1 for h in heads if misstally.jury_of(P, lab.roster, h, s) is not None))
    lab.set_behavior([x], "silent")
    for h in heads:
        lab.tally_send(h)
    e = lab.roster.current()
    book = lab.roster.tally_book
    c = misstally.consensus_of(P, lab.roster, e, x)
    proven = lab.tally_close(e)
    pen = misstally.penalized(P, lab.roster, e)
    u = misstally.node_key(lab.roster, e, x) if P.distinct_nodes else x
    k = len(proven.get(u, []))
    check("proven.silent_seat_by_own_tier_consensus", k >= 1 and c >= 0 and
          len(book.tallies) >= P.tally_consensuses * len(lab.roster.tier_pools.levels) and
          (k >= 2) == (u in pen) and pen <= {u},
          f"seat proven {k} times by consensus {c} of {len(book.tallies)}; penalized {sorted(pen)}")

def t_intro126_latency(n=N):
    arms = {}
    for arm, kw in (("off", OFF), ("on", {})):
        P = default_params(**kw)
        lab = Lab(P, seats=SEATS, seed=51)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = {"off": [], "on": []}, {"off": [], "on": []}
    heads = []
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            if arm == "on":
                heads.append(a.head)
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
    P, lab = arms["on"][0], arms["on"][1]
    for h in heads:
        lab.tally_send(h)
    proven = lab.tally_close(lab.roster.current())
    check("intro126.honest_path_nothing_proven", P.node_cons_by_tier and not proven,
          f"{len(heads)} heads tallied, proven {len(proven)}")
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_layout, t_proven, t_intro126_latency):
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
    json.dump({"test": "gapA_node_cons_default_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
