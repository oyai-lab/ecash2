import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, H, default_params, seed_preset, acceptance_ok
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_late_fold_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 8

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)[:600]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail else ""), flush=True)

def t_params():
    D = default_params()
    check("params.intro126_late_fold_on", D.late_fold is True and D.fold_window == 2, (D.late_fold, D.fold_window))
    check("params.Params_off", Params().late_fold is False)
    check("params.earlier_by_override", Params(**seed_preset("intro126", late_fold=False)).late_fold is False)
    check("params.fund_cover_is_the_window", D.fund_whole_epochs == D.fold_window + 1,
          (D.fund_whole_epochs, D.fold_window))

def fold_at(k, seed, **kw):

    P = default_params(**kw)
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
    got = {k: fold_at(k, 61 + k) for k in (0, 2, 3, 6)}
    TIMES["fold_on"] = got
    check("fold.on_folds_in_the_window", got[0] is None and got[2] is None, got)
    check("fold.on_folds_after_the_window", got[3] is None and got[6] is None, got)
    off = fold_at(3, 71, late_fold=False)
    TIMES["fold_off_e3"] = off
    check("fold.off_refused_at_e_plus_3", off is not None, off)

def t_checked():

    P = default_params()
    lab = Lab(P, seats=300, seed=81)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000}])
    lab.tick(3)
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    first = acceptance_ok(P, lab.roster, c2)
    lab.tick(2)
    try:
        c3 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
        again = acceptance_ok(P, lab.roster, c3)
        again = "accepted" if again is None else again
    except Exception as e:
        again = f"{type(e).__name__}: {e}"
    TIMES["checked"] = {"first_at_e3": first, "again_at_e5": again}
    check("checked.late_fold_once", first is None, first)
    check("checked.late_fold_twice_refused", again != "accepted", again)

def lock_epochs(k=4, seed=43520, **kw):

    P = default_params(**kw)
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
    on, off = lock_epochs(), lock_epochs(late_fold=False)
    TIMES["lock"] = {"on": on, "off": off}
    held_on = [j for j, (h, n) in on.items() if h]
    held_off = [j for j, (h, n) in off.items() if h]
    check("lock.on_three_epochs_only", held_on == [1, 2] and on[3][1] > 0 and on[3][0] == 0, on)
    check("lock.same_as_off", held_on == held_off, (on, off))

def t_latency(n=N):
    ar = {}
    for arm, kw in (("off", dict(late_fold=False)), ("on", {})):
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
          f"pay {rp:.3f}, fold {rf:.3f} of late_fold off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_fold, t_checked, t_lock, t_latency) if not ONLY or g.__name__ in ONLY]:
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
    json.dump({"test": "gapA_late_fold_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1, default=str)
sys.exit(0 if passed == len(RES) else 1)
