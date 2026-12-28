import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally, miss
from ecash2.core import Lab, Params, seed_preset, default_params, acceptance_ok
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_miss_default_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
OFF = dict(miss_tally=False, miss_reports=False, tally_false_penalty=True)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_tallies_on_false_penalty_off", D.miss_tally and D.miss_reports and D.miss_per_seat and
          D.tally_false_penalty is False, (D.miss_tally, D.miss_reports, D.miss_per_seat, D.tally_false_penalty))
    check("params.off_unchanged", P0.tally_false_penalty is True and not P0.miss_tally and not P0.miss_reports)
    E = default_params(**OFF)
    check("params.earlier_intro126_by_override", not E.miss_tally and not E.miss_reports and
          not getattr(E, "miss_per_seat", False) and E.tally_false_penalty)
    try:
        Params(**seed_preset("c32", miss_tally=True, tally_false_penalty=1))
        check("params.false_penalty_must_be_bool", False)
    except ValueError:
        check("params.false_penalty_must_be_bool", True)

def false_run(penalty):
    P = Params(**seed_preset("c32", miss_tally=True, tally_false_penalty=penalty))
    lab = Lab(P, seats=160, seed=61)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    certs, named, rot = [], [], set()
    liars = random.Random(11).sample([c.seat for c in lab.checkers], 60)
    for _ in range(3):
        lab.roster.slot_wait(a.head["round"] + 1)
        h = a.head
        c = a.pay([{"payee": b.account, "amount": 1_000}])
        certs.append(c)
        lab.set_behavior(liars, "rotten")
        places = misstally.juries(P, lab.roster, h)[0][0]
        x = next(s for s in places if s in (c.sigs or {}) and s not in liars)
        st = misstally.statements(lab, h, accused=[x])
        lab.tally_send(h, st)
        lab.set_behavior(liars, "honest")
        rot |= {j for _s, _x, j, _g in st}
    e = lab.roster.current()
    for c in certs:
        named += lab.roster.tally_book.refute(P, lab.roster, c)
    proven = lab.tally_close(e)
    pen = misstally.penalized(P, lab.roster, e)
    twice = {j for j in rot if sum(1 for q, _x in named if q == j) >= 2}
    left = sum(len(t.pending) for t in lab.roster.tally_book.tallies)
    return named, proven, pen, twice, liars, left

def t_false():
    named, proven, pen, twice, liars, left = false_run(False)
    check("false.refuted_dropped_no_penalty", named and {q for q, _x in named} <= set(liars) and
          not proven and not pen and twice and left == 0,
          f"{len(named)} refuted, {len(twice)} jurors with two, penalized {len(pen)}, pending left {left}")
    named, proven, pen, twice, _l, _ = false_run(True)
    check("false.as_built_with_switch_on_penalizes_at_two", named and not proven and pen == twice and twice,
          f"{len(named)} refuted, penalized {len(pen)} of {len(twice)} with two")

def t_proven():
    P = Params(**seed_preset("c32", miss_tally=True, tally_false_penalty=False))
    lab = Lab(P, seats=160, seed=53)
    heads = []
    for i in range(6):
        a = lab.open_account(f"p{i}", 2_000_000)
        lab.roster.slot_wait(a.head["round"] + 1)
        heads.append(a.head)
    pool = [c.seat for c in lab.checkers]
    x = max(pool, key=lambda s: sum(1 for h in heads if misstally.jury_of(P, lab.roster, h, s) is not None))
    lab.set_behavior([x], "silent")
    for h in heads:
        lab.tally_send(h)
    e = lab.roster.current()
    proven = lab.tally_close(e)
    pen = misstally.penalized(P, lab.roster, e)
    k = len(proven.get(x, []))
    check("proven.silent_seat_still_penalized_at_two", (k >= 2) == (x in pen) and pen <= {x} and k >= 1,
          f"seat proven {k} times; penalized {sorted(pen)}")

def t_intro126_latency(n=N):
    arms = {}
    for arm, kw in (("off", OFF), ("on", {})):
        P = default_params(**kw)
        lab = Lab(P, seats=400, seed=51)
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
    items = [(r, h) for h in heads for r in [miss.report(lab, h)] if r is not None]
    lab.fold_misses(items)
    e = lab.roster.current()
    proven = lab.tally_close(e)
    removed = lab.tally_epoch(e)
    check("intro126.honest_path_tally_and_miss_records_off_path_nothing_proven",
          P.miss_tally and P.miss_reports and not proven and not items and not removed,
          f"{len(heads)} heads tallied, proven {len(proven)}, miss records {len(items)}, removed {len(removed)}")
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_false, t_proven, t_intro126_latency):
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
    json.dump({"test": "gapA_miss_default_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
