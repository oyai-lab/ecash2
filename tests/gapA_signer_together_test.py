import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, default_params, seed_preset, acceptance_ok,
                         signer_places, verifier_places, head_digest)
from ecash2 import strike
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_signer_together_test.json")
LABW = dict(strike_draw=200, strike_need=101)
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 8
_PICK = strike.pick_replacement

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

def run(together, n_silent, silent_reps, seed, cap=0):
    kw = dict(LABW, signer_together=together)
    if cap:
        kw["strike_cap"] = cap
    P = default_params(**kw)
    lab = Lab(P, seats=400, seed=seed)
    clk = Clk()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep, path=None)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    vp = set(verifier_places(P, lab.roster, a.head))
    sp = signer_places(P, lab.roster, a.head)
    quiet = [s for s in sp if s not in vp][-n_silent:]
    lab.set_behavior(quiet, "silent")
    picked = []

    def pick(*args, **kws):
        y = _PICK(*args, **kws)
        picked.append(y)
        if len(picked) <= silent_reps:
            lab.set_behavior([y], "silent")
        return y

    strike.pick_replacement = pick
    cert = None
    try:
        c0 = clk.t
        try:
            cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
        except Exception as e:
            got = {"_": repr(e)[:80]}
    finally:
        strike.pick_replacement = _PICK
    folded = None
    if cert is not None:
        lab.set_behavior(quiet + picked, "honest")
        c2 = shop.pay([], [{"kind": "credit", "cert_obj": cert, "out": 0}])
        folded = acceptance_ok(P, lab.roster, c2) is None
    return dict(done=cert is not None, draws=sum(book.drawn.values()), picked=len(picked),
                windows=round((clk.t - c0) / P.strike_window, 2), lab_clock_s=clk.t - c0, folded=folded)

def t_params():
    check("params.off_in_Params", Params().signer_together is False)
    check("params.on_in_intro126", default_params().signer_together is True)
    check("params.earlier_by_hand", Params(**seed_preset("intro126", signer_together=False)).signer_together is False)
    try:
        Params(signer_together=1)
        check("params.refuses_non_bool", False, "accepted")
    except ValueError as e:
        check("params.refuses_non_bool", True, e)

def t_short8():
    s, t = run(False, 50, 0, 11), run(True, 50, 0, 11)
    TIMES["short8"] = {"serial": s, "together": t}
    check("short8.together_one_window_serial_eight", s["done"] and t["done"] and s["folded"] and t["folded"]
          and s["draws"] == t["draws"] == 8 and t["windows"] == 1 and s["windows"] == 8, TIMES["short8"])

def t_restrike():
    s, t = run(False, 43, 3, 13), run(True, 43, 3, 13)
    TIMES["restrike"] = {"serial": s, "together": t}
    check("restrike.same_draws_same_windows", s["done"] and t["done"] and s["draws"] == t["draws"] == 4
          and t["windows"] == s["windows"] == 4, TIMES["restrike"])

def t_cap():
    s, t = run(False, 50, 0, 11, cap=5), run(True, 50, 0, 11, cap=5)
    TIMES["cap"] = {"serial": s, "together": t}
    check("cap.short_above_cap_no_draw", not s["done"] and not t["done"] and s["draws"] == t["draws"] == 0,
          TIMES["cap"])

def t_draws():
    s, t = run(False, 50, 12, 17), run(True, 50, 12, 17)
    TIMES["draws"] = {"serial": s, "together": t}
    check("draws.no_draw_the_serial_order_would_not_spend", s["done"] and t["done"] and t["draws"] <= s["draws"]
          and t["windows"] < s["windows"], TIMES["draws"])

def t_latency(n=N):
    ar = {}
    for arm, kw in (("off", dict(signer_together=False)), ("on", {})):
        P = default_params(**kw)
        lab = Lab(P, seats=400, seed=41)
        ar[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = ({"off": [], "on": []} for _ in range(2))
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = ar[arm]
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
for f in [g for g in (t_params, t_short8, t_restrike, t_cap, t_draws, t_latency) if not ONLY or g.__name__ in ONLY]:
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
    json.dump({"test": "gapA_signer_together_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1, default=str)
sys.exit(0 if passed == len(RES) else 1)
