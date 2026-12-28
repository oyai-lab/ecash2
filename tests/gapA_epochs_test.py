import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, signer_places, verifier_places, acceptance_ok
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_epochs_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
OFF = dict(epoch_seconds=0.0, pop_keep=False)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0, E = default_params(), Params(), default_params(**OFF)
    check("params.intro126_timed_30s_pop_keep", D.epoch_seconds == 30.0 and D.pop_keep and
          D.epoch_seconds > D.call_timeout, (D.epoch_seconds, D.pop_keep, D.call_timeout))
    check("params.off_in_Params_and_by_override", P0.epoch_seconds == 0 and not P0.pop_keep and
          E.epoch_seconds == 0 and not E.pop_keep)

def t_clock_pinned():
    P = default_params()
    lab = Lab(P, seats=400, seed=3)
    a, b = lab.open_account("a", 90_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000}])
    e0 = len(lab.roster.epochs)
    steps = [lab.clock_tick(1000.0), lab.clock_tick(1029.0), lab.clock_tick(1030.0)]
    check("clock.one_epoch_at_30", steps == [0, 0, 1] and len(lab.roster.epochs) == e0 + 1, steps)
    if a.head.get("round") is not None:
        lab.roster.slot_wait(a.head["round"] + 1)
    sp0, vp0 = signer_places(P, lab.roster, a.head), verifier_places(P, lab.roster, a.head)
    k = lab.clock_tick(1120.0)
    sp1, vp1 = signer_places(P, lab.roster, a.head), verifier_places(P, lab.roster, a.head)
    check("clock.three_more_epochs", k == 3 and len(lab.roster.epochs) == e0 + 4, k)
    check("pinned.same_places", sp0 == sp1 and vp0 == vp1, f"signers {len(sp1)}, checkers {len(vp1)}")
    c = a.pay([{"payee": b.account, "amount": 1_000}])
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("pinned.pays_and_folds_after_clock_epochs", len(c.sigs) >= P.n and acceptance_ok(P, lab.roster, c2) is None,
          f"sigs {len(c.sigs)}")

def t_cost(k=3):
    out = {}
    for arm, keep in (("without", False), ("with", True)):
        P = default_params(pop_keep=keep)
        lab = Lab(P, seats=400, seed=5)
        lab.tick()
        t = time.perf_counter()
        lab.tick(k)
        out[arm] = (time.perf_counter() - t) / k
    TIMES["epoch_change_s"] = out
    check("cost.epoch_change_pop_keep", out["with"] <= out["without"],
          f"{out['with'] * 1000:.0f} ms with pop_keep, {out['without'] * 1000:.0f} ms without, an epoch change at 400 "
          f"seats (MEASURED); 2,880 epochs a day at 30 s (DERIVED)")

def t_latency(n=N):
    arms = {}
    for arm, kw in (("off", OFF), ("on", {})):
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
    o = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])} for arm in tp}
    rp = o["on"]["pay_median_s"] / o["off"]["pay_median_s"]
    rf = o["on"]["fold_median_s"] / o["off"]["fold_median_s"]
    o.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = o
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_clock_pinned, t_cost, t_latency):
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
    json.dump({"test": "gapA_epochs_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
