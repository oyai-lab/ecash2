import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, default_params,
                         double_body_payer, deser, ser, acceptance_ok)
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_release_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def out(p, amount=1_000):
    return [{"payee": p.account, "amount": amount}]

def setup(P, seed):
    lab = Lab(P, seats=400, seed=seed)
    a, b, c = lab.open_account("a", 90_000_000), lab.open_account("b", 0), lab.open_account("c", 0)
    a.pay(out(b))
    if a.head.get("round") is not None:
        lab.roster.slot_wait(a.head["round"] + 1)
    return lab, a, b, c

def t_params():
    D, P0 = default_params(), Params()
    check("params.on_in_intro126_off_in_Params", D.head_release_check and D.head_convict and D.payer_convict and
          not P0.head_release_check)
    check("params.earlier_intro126_by_override", not default_params(head_release_check=False).head_release_check)

def t_escape():
    for on in (True, False):
        P = default_params(head_release_check=on)
        lab, a, b, c = setup(P, 13)
        r = lab.roster
        acct = a.head["account"]
        x = a.collect(a.build(out(b), [], epoch=r.current()))
        y = a.build(out(c, 2_000), [], epoch=r.current())
        y.releases = [{"body": x.body}]
        a.sign_owner(y)
        offline = double_body_payer(P, r, x, y)
        why = refuses(lambda: a.collect(y))
        conv = acct in getattr(r, "convicted", {})
        if on:
            check("escape.intro126_bare_release_convicts", offline == acct and why is not None and conv,
                  f"{why}; convicted {conv}")
        else:
            check("escape.off_as_built_escapes", offline is None and why is not None and not conv,
                  f"{why}; convicted {conv}")

def t_honest():
    P = default_params()
    lab, a, b, c = setup(P, 12)
    r = lab.roster
    x = a.sign_owner(a.build(out(b), [], epoch=r.current()))
    rel = a.abandon(x.body)
    y = a.build(out(c, 2_000), [], epoch=r.current())
    y.releases = [rel]
    a.sign_owner(y)
    s = deser(ser(y))
    s.releases = None
    check("honest.valid_release_exempts_stripped_is_no_evidence", double_body_payer(P, r, x, y) is None and
          double_body_payer(P, r, x, s) is None and "rd" in y.owner)

def t_latency(n=N):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = default_params(head_release_check=on)
        lab = Lab(P, seats=400, seed=51)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = {"off": [], "on": []}, {"off": [], "on": []}
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            c = a.pay(out(b))
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tp[arm].append(d1)
                tf[arm].append(d2)
    out_ = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])}
            for arm in tp}
    rp = out_["on"]["pay_median_s"] / out_["off"]["pay_median_s"]
    rf = out_["on"]["fold_median_s"] / out_["off"]["fold_median_s"]
    out_.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out_
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_escape, t_honest, t_latency):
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
    json.dump({"test": "gapA_release_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
