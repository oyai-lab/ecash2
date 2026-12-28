import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, H, default_params, seed_preset, acceptance_ok
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_fold_window_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 8

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)[:600]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail else ""), flush=True)

def t_params():
    D = default_params()
    check("params.intro126_fold_window_2", D.fold_window == 2 and D.epoch_grace == 1, (D.fold_window, D.epoch_grace))
    check("params.Params_3", Params().fold_window == 3)
    check("params.earlier_by_override", Params(**seed_preset("intro126", fold_window=3)).fold_window == 3)

def fold_at(fw, k, seed):

    P = default_params(fold_window=fw, late_fold=False)
    lab = Lab(P, seats=300, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000}])
    if k:
        lab.tick(k)
    try:
        c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
        return acceptance_ok(P, lab.roster, c2)
    except Exception as e:
        return f"{type(e).__name__}: {e}"

def t_fold():
    got = {k: fold_at(2, k, 31 + k) for k in (0, 2, 3)}
    TIMES["fold_fw2"] = got
    check("fold.fw2_folds_through_e_plus_2", got[0] is None and got[2] is None, got)
    check("fold.fw2_refused_at_e_plus_3", got[3] is not None, got[3])
    old = fold_at(3, 3, 41)
    check("fold.fw3_still_folds_at_e_plus_3", old is None, old)

def lock_epochs(fw, k=4, seed=42320):

    P = default_params(fold_window=fw)
    lab = Lab(P, seats=300, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    keys0 = {c.seat: set(c.open) for c in lab.checkers if c.open}
    out = {}
    for j in range(1, k + 1):
        lab.tick(1)
        x, y = lab.open_account(f"x{j}", 50_000_000), lab.open_account(f"y{j}", 0)
        h0 = dict(x.head)
        x.pay([{"payee": y.account, "amount": 1_000_000}])
        mine = H("claim", h0["account"], h0["index"])
        again = [c for c in lab.checkers if c.seat in keys0 and mine in c.open]
        out[j] = (sum(1 for c in again if keys0[c.seat] & set(c.open)), len(again))
    return out

def t_lock():
    l2, l3 = lock_epochs(2), lock_epochs(3)
    TIMES["lock"] = {"fw2": l2, "fw3": l3}
    held2 = [j for j, (h, n) in l2.items() if h]
    held3 = [j for j, (h, n) in l3.items() if h]
    check("lock.fw2_three_epochs", held2 == [1, 2] and l2[3][1] > 0 and l2[3][0] == 0, l2)
    check("lock.fw3_four_epochs", held3 == [1, 2, 3] and l3[4][1] > 0 and l3[4][0] == 0, l3)

def t_latency(n=N):
    ar = {}
    for arm, kw in (("off", dict(fold_window=3)), ("on", {})):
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
          f"pay {rp:.3f}, fold {rf:.3f} of fold_window 3 ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_fold, t_lock, t_latency) if not ONLY or g.__name__ in ONLY]:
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
    json.dump({"test": "gapA_fold_window_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1, default=str)
sys.exit(0 if passed == len(RES) else 1)
