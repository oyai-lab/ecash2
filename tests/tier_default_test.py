import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Refused, acceptance_ok, default_params, signer_places, stake_share,
                         verifier_places)
from ecash2 import pools

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "tier_default_test.json")
SEATS = 480

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def world(on, seed=44):

    P = default_params(tier_pools=on, tier_nested=False, call_timeout=60.0, epoch_seconds=60.0)
    lab = Lab(P, seats=SEATS, seed=seed)
    tp = pools.lab_tiers(lab)
    return P, lab, tp

def table(P, lab, head):
    return set(signer_places(P, lab.roster, head)) | set(verifier_places(P, lab.roster, head))

def t_layout():
    P, lab, tp = world(True)
    e = lab.roster.current()
    lay = tp.layout(lab.roster, e)
    sizes = {t: [len(p) for p in ps] for t, ps in lay["pools"].items()}
    check("layout.one_pool_of_160_each", sizes == {"coin": [160], "banknote": [160], "wire": [160]}, sizes)
    k = stake_share(P)
    bad = [s for s, (t, _) in lay["seat"].items() if tp._stake(lab.roster, e, s) < k * tp.level(t).cap]
    check("layout.stakes_cover_caps", not bad, f"{len(bad)} short")
    check("layout.default_tier_banknote", tp.default_tier == "banknote")

def t_pay_fold():
    P, lab, tp = world(True)
    e = lab.roster.current()
    lay = tp.layout(lab.roster, e)
    a, b = lab.open_account("a", 90_000_000), lab.open_account("b", 0)
    ta = table(P, lab, a.head)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    tb = table(P, lab, b.head)
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("pay_fold.accepted", acceptance_ok(P, lab.roster, c2) is None)
    pa = {lay["seat"].get(s) for s in ta}
    pb = {lay["seat"].get(s) for s in tb}
    check("pay_fold.payer_table_in_one_banknote_pool", len(pa) == 1 and next(iter(pa))[0] == "banknote", pa)
    check("pay_fold.payee_table_in_one_banknote_pool", len(pb) == 1 and next(iter(pb))[0] == "banknote", pb)
    check("pay_fold.table_size", len(ta) == P.m + P.v, len(ta))

def t_coin():
    P, lab, tp = world(True)
    lay = tp.layout(lab.roster, lab.roster.current())
    w = lab.open_account("c", 50_000_000, tier="coin")
    t = {lay["seat"].get(s, (None,))[0] for s in table(P, lab, w.head)}
    check("coin.draws_only_coin_seats", t == {"coin"}, t)
    big = dict(w.head, balance=301_000_000)
    try:
        signer_places(P, lab.roster, big)
        check("coin.over_cap_refused", False, "drawn")
    except Refused as x:
        check("coin.over_cap_refused", "more than tier coin" in str(x), x)

def t_off_same():
    P, lab, tp = world(False)
    lay = tp.layout(lab.roster, lab.roster.current())
    a = lab.open_account("a", 90_000_000)
    t = {lay["seat"].get(s) for s in table(P, lab, a.head)}
    check("off_same.plain_draw_not_one_pool", len(t) > 1, len(t))

def t_latency(n):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P, lab, tp = world(on, seed=45)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp_, tf = ({"off": [], "on": []} for _ in range(2))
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
            if i >= 1:
                tp_[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": round(statistics.median(tp_[arm]), 4),
                 "fold_median_s": round(statistics.median(tf[arm]), 4),
                 "pay_max_s": round(max(tp_[arm]), 4), "fold_max_s": round(max(tf[arm]), 4)} for arm in tp_}
    out["ratio_pay"] = round(out["on"]["pay_median_s"] / out["off"]["pay_median_s"], 3)
    out["ratio_fold"] = round(out["on"]["fold_median_s"] / out["off"]["fold_median_s"], 3)
    out["n_an_arm"] = n
    print(json.dumps(out), flush=True)
    check("latency.measured", True, out)
    return out

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    for f in (t_layout, t_pay_fold, t_coin, t_off_same):
        try:
            f()
        except Exception as x:
            check(f.__name__ + ".ran", False, repr(x))
    lat = t_latency(n)
    ok = sum(r["pass"] for r in RES)
    out = {"pass": ok, "of": len(RES), "seconds": round(time.time() - T0, 1), "latency": lat, "seats": SEATS,
           "basis": "MEASURED, one process on the 2-core lab; lab layout ASSUMED (pools.lab_tiers)",
           "env": {k: os.environ.get(k, "") for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}, "checks": RES}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"{ok} of {len(RES)} passed", flush=True)
    sys.exit(0 if ok == len(RES) else 1)
