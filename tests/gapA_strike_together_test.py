import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, default_params, seed_preset, acceptance_ok,
                         signer_places, verifier_places)
from ecash2 import strike
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_strike_together_test.json")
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
    check("params.off_in_Params", Params().strike_together is False)
    check("params.on_in_intro126", default_params().strike_together is True)
    check("params.earlier_intro126", Params(**seed_preset("intro126", strike_together=False)).strike_together is False)
    try:
        Params(strike_together=1)
        check("params.refuses_non_bool", False, "accepted")
    except ValueError as e:
        check("params.refuses_non_bool", True, e)

def run(together, k, seed):
    P = default_params(strike_together=together, **LABW)
    lab = Lab(P, seats=400, seed=seed)
    clk = Clk()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep, path=None)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    vp = verifier_places(P, lab.roster, a.head)
    sp = set(signer_places(P, lab.roster, a.head))
    quiet = [s for s in vp if s not in sp][-k:]
    lab.set_behavior(quiet, "silent")
    c0, t = clk.t, time.perf_counter()
    cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
    wall = time.perf_counter() - t
    why = acceptance_ok(P, lab.roster, cert)
    folded = None
    if why is None:
        lab.set_behavior(quiet, "honest")
        c2 = shop.pay([], [{"kind": "credit", "cert_obj": cert, "out": 0}])
        folded = acceptance_ok(P, lab.roster, c2) is None
    return dict(why=why, struck=len(got), lab_clock_s=clk.t - c0, draws=sum(book.drawn.values()),
                replaced=len(book.replaced), folded=folded, wall_s=wall, rep_off_table=not (set(got.values()) & (
                    set(signer_places(P, lab.roster, cert.spent_head())) | set(vp))))

def t_one():
    D = default_params()
    k = D.v - D.u + 1
    s, g = run(False, k, 3), run(True, k, 3)
    TIMES["one"] = {"serial": s, "together": g}
    check("one.together_one_struck_completes_folds", g["why"] is None and g["struck"] == 1 and g["folded"], g)
    check("one.same_draws_and_window_as_serial", g["draws"] == s["draws"] == 1 and
          g["lab_clock_s"] == s["lab_clock_s"], f"serial {s['draws']} draws {s['lab_clock_s']:.0f} s; "
          f"together {g['draws']} draws {g['lab_clock_s']:.0f} s")

def t_many():
    D = default_params()
    k = D.v - D.u + 13
    s, g = run(False, k, 5), run(True, k, 5)
    TIMES["many"] = {"serial": s, "together": g}
    check("many.serial_13_struck_13_windows", s["why"] is None and s["struck"] == 13 and s["lab_clock_s"] >= 13 * 60,
          f"{s['struck']} struck, lab clock {s['lab_clock_s']:.0f} s (MEASURED)")
    check("many.together_13_struck_completes_folds", g["why"] is None and g["struck"] == 13 and g["folded"]
          and g["rep_off_table"], g)
    check("many.together_one_window", g["lab_clock_s"] < 2 * 60,
          f"lab clock {g['lab_clock_s']:.0f} s against {s['lab_clock_s']:.0f} s serial (strike_window 60 s, MEASURED)")
    check("many.same_draws_as_serial", g["draws"] == s["draws"] == 13, f"serial {s['draws']}, together {g['draws']}")

def t_over():
    D = default_params()
    k = D.v - D.u + 14
    for together in (False, True):
        o = run(together, k, 7)
        check(f"over.{'together' if together else 'serial'}_20_silent_waits_no_draw",
              o["why"] is not None and o["struck"] == 0 and o["draws"] == 0 and o["replaced"] == 0, o)

def t_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(strike_together=False)), ("on", {})):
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
for f in [g for g in (t_params, t_one, t_many, t_over, t_latency) if not ONLY or g.__name__ in ONLY]:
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
    json.dump({"test": "gapA_strike_together_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1, default=str)
sys.exit(0 if passed == len(RES) else 1)
