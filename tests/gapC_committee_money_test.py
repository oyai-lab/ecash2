import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, acceptance_ok, default_params
from ecash2 import committeesize as cs, pools

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapC", "committee_money_test.json")
SEATS = 480
USD = 1_000_000

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_rule():
    P = default_params()
    check("rule.need_two_thirds", (cs.need(40), cs.need(3), cs.need(160)) == (27, 3, 107))
    check("rule.tail_exact_small", abs(cs.tail(3, 0.5, 2) - 0.5) < 1e-12 and cs.tail(5, 0.3, 6) == 0.0)
    sizes = [cs.size_for("loss", int(d * USD), 40, P) for d in (0, 1e3, 1e6, 1e9, 1e12)]
    check("rule.grows_with_money", sizes == sorted(sizes) and sizes[0] == 40 and sizes[-1] > sizes[2] > 40, sizes)

    steps = [b - a for a, b in zip(sizes[2:], sizes[3:])]
    check("rule.logarithmic", max(steps) - min(steps) <= 6, (sizes, steps))
    for d, m in zip((1e6, 1e9, 1e12), sizes[2:]):
        ok = d * USD * cs.capture(m, P) <= P.committee_loss_budget and \
            (m == 40 or d * USD * cs.capture(m - 1, P) > P.committee_loss_budget)
        check(f"rule.smallest_within_budget_{int(d):d}", ok, (m, cs.capture(m, P)))
    check("rule.never_under_base", cs.size_for("loss", 0, 64, P) == 64)
    P60 = default_params(committee_size_max=60)
    check("rule.never_over_max", cs.size_for("loss", 10 ** 18 * USD, 40, P60) == 60
          and cs.size_for("loss", 10 ** 18 * USD, 40, P) > 60)
    try:
        cs.size_for("nosuch", 1, 40, P)
        check("rule.unknown_refused", False)
    except ValueError:
        check("rule.unknown_refused", True)
    cs.register("double_test", lambda held, base, P: 2 * base)
    check("rule.pluggable", cs.size_for("double_test", 0, 40, P) == 80)

def world(on=True, seed=46):
    P = default_params(tier_pools=True, committee_by_money=on, call_timeout=60.0, epoch_seconds=60.0)
    lab = Lab(P, seats=SEATS, seed=seed)
    tp = pools.lab_tiers(lab)
    return P, lab, tp

def t_lab():
    P, lab, tp = world(True)
    r = lab.roster
    e0 = r.current()
    before = {k: len(v) for k, v in tp.committees(r, e0).items()}
    a = lab.open_account("a", 500 * USD, tier="banknote")
    b = lab.open_account("b", 0, tier="banknote")
    lab.open_account("c", 5 * USD, tier="coin")
    sz = tp.sizer
    check("lab.wires_counted_by_tier", sz is not None and sz.held["banknote"] >= 500 * USD
          and 5 * USD <= sz.held["coin"] < 500 * USD and sz.held["wire"] == 0,
          None if sz is None else sz.held)
    sz.held["banknote"] = 10 ** 9 * USD
    out = lab.committee_size_epoch(e0)
    want = cs.size_for("loss", sz.held["banknote"], 40, P)
    check("lab.next_size_follows_money", out["banknote"]["size"] == want > 40 and out["wire"]["size"] == 40, out)
    check("lab.drawn_not_changed", {k: len(v) for k, v in tp.committees(r, e0).items()} == before, before)
    lab.tick()
    e1 = r.current()
    cm = tp.committees(r, e1)
    sizes = {k: len(v) for k, v in cm.items()}
    check("lab.account_committee_sized", sizes["account:banknote"] == want, sizes)
    check("lab.node_committee_unchanged", all(sizes[k] == before[k] for k in sizes if not k.startswith("account:")),
          (sizes, before))
    if not getattr(P, "committee_share_small", False):
        seen = [s for v in cm.values() for s in v]
        check("lab.no_seat_on_two", len(seen) == len(set(seen)), len(seen))
    check("lab.committee_decides", tp.committee(r, "account:banknote", e1) is not None)

    sz.held["banknote"] = 10 ** 30 * USD
    lab.committee_size_epoch(e1)
    lab.tick()
    e2 = r.current()
    free = len([s for s, (t, _) in tp.layout(r, e2)["seat"].items() if t == "banknote"]) - \
        sum(len(v) for k, v in tp.committees(r, e2).items() if k.startswith("node:banknote"))
    n2 = len(tp.committees(r, e2)["account:banknote"])
    check("lab.cut_to_free_seats", n2 == free and sz.counts["cut"] >= 1 and n2 < P.committee_size_max,
          (n2, free, sz.counts))
    check("lab.cut_committee_decides", tp.committee(r, "account:banknote", e2) is not None)
    c = a.pay([{"payee": b.account, "amount": USD}])
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("lab.pay_and_fold", acceptance_ok(P, r, c2) is None)

def t_off():
    P, lab, tp = world(False)
    lab.open_account("a", 500 * USD, tier="banknote")
    check("off.step_does_nothing", lab.committee_size_epoch() == {} and tp.sizer is None)
    lab.tick()
    sizes = {k: len(v) for k, v in tp.committees(lab.roster, lab.roster.current()).items()}
    check("off.sizes_as_configured", sizes.get("account:banknote") == pools.LAB_COMMITTEE, sizes)

def t_latency(n):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P, lab, tp = world(on, seed=47)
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
                lab.committee_size_epoch()
                ts.append(time.perf_counter() - t)
            lab.tick()
            if i >= 1:
                tp_[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": round(statistics.median(tp_[arm]), 4),
                 "fold_median_s": round(statistics.median(tf[arm]), 4)} for arm in tp_}
    out["ratio_pay"] = round(out["on"]["pay_median_s"] / out["off"]["pay_median_s"], 3)
    out["ratio_fold"] = round(out["on"]["fold_median_s"] / out["off"]["fold_median_s"], 3)
    out["epoch_step_median_s"] = round(statistics.median(ts), 5)
    out["n_an_arm"] = n
    print(json.dumps(out), flush=True)
    check("latency.within_10pct", out["ratio_pay"] <= 1.10 and out["ratio_fold"] <= 1.10, out)
    return out

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    for f in (t_rule, t_lab, t_off):
        try:
            f()
        except Exception as x:
            import traceback
            traceback.print_exc()
            check(f.__name__ + ".ran", False, repr(x))
    lat = t_latency(n)
    ok = sum(r["pass"] for r in RES)
    out = {"pass": ok, "of": len(RES), "seconds": round(time.time() - T0, 1), "latency": lat, "seats": SEATS,
           "basis": "MEASURED, one process on the 2-core cloud container; lab layout ASSUMED (pools.lab_tiers); "
                    "policy numbers ASSUMED (committee_loss_budget, committee_size_max)",
           "env": {k: os.environ.get(k, "") for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}, "checks": RES}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"{ok} of {len(RES)} passed", flush=True)
    sys.exit(0 if ok == len(RES) else 1)
