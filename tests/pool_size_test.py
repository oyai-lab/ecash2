import itertools
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, acceptance_ok, default_params, signer_places, verifier_places
from ecash2 import pools

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "pool_size_test.json")
SEATS = 480

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def world(pool_size, seed=44):
    P = default_params(tier_pools=True, call_timeout=60.0, epoch_seconds=60.0)
    lab = Lab(P, seats=SEATS, seed=seed)
    lv = [x for x in pools.lab_levels(P) if x.name == "banknote"]
    tp = pools.lab_tiers(lab, levels=lv, pool_size=pool_size)
    return P, lab, tp

def arm(pool_size, k):
    P, lab, tp = world(pool_size)
    lay = tp.layout(lab.roster, lab.roster.current())
    sizes = [len(p) for p in lay["pools"]["banknote"]]
    a = lab.open_account("a", 90_000_000)
    tabs = []
    for j in range(k):
        h = dict(a.head, index=a.head["index"] + j)
        s = frozenset(signer_places(P, lab.roster, h)) | frozenset(verifier_places(P, lab.roster, h))
        pl = {lay["seat"][x][1] for x in s}
        tabs.append((pl, s))
    t = P.m + P.v
    one_pool = all(len(pl) == 1 for pl, _ in tabs)
    by_pool = {}
    for pl, s in tabs:
        by_pool.setdefault(next(iter(pl)), []).append(s)
    ov = [len(x & y) for ss in by_pool.values() for x, y in itertools.combinations(ss, 2)]
    n_pool = statistics.mean(sizes)
    return {"pool_size": pool_size, "pools": sizes, "heads": k, "one_pool_each": one_pool,
            "distinct_tables": len({s for _, s in tabs}), "pairs_in_one_pool": len(ov),
            "mean_overlap_measured": round(statistics.mean(ov), 2) if ov else None,
            "mean_overlap_derived": round(t * t / n_pool, 2), "table": t}

if __name__ == "__main__":
    k = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    arms = {}
    for ps, want in ((160, [160, 160, 160]), (240, [240, 240]), (480, [480])):
        try:
            r = arms[ps] = arm(ps, k)
            print(json.dumps(r), flush=True)
            check(f"sizes.{ps}", r["pools"] == want, r["pools"])
            check(f"same_pool.{ps}", r["one_pool_each"])
            if ps == 160:
                check("p160_fixed.one_set_per_pool", r["distinct_tables"] <= len(want) and
                      r["mean_overlap_measured"] == r["table"], r)
            else:
                ok = r["distinct_tables"] == k and r["mean_overlap_measured"] is not None and \
                    abs(r["mean_overlap_measured"] - r["mean_overlap_derived"]) <= 0.1 * r["mean_overlap_derived"]
                check(f"varies.{ps}", ok, r)
        except Exception as x:
            check(f"arm.{ps}.ran", False, repr(x))
    try:
        P, lab, tp = world(240, seed=45)
        a, b = lab.open_account("a", 90_000_000), lab.open_account("b", 0)
        t0 = time.perf_counter()
        c = a.pay([{"payee": b.account, "amount": 1_000_000}])
        t1 = time.perf_counter()
        c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
        t2 = time.perf_counter()
        check("pay_fold.240_accepted", acceptance_ok(P, lab.roster, c2) is None,
              f"pay {t1 - t0:.2f} s, fold {t2 - t1:.2f} s (one each; 2-core lab shared with an attack pass: not a timing)")
    except Exception as x:
        check("pay_fold.ran", False, repr(x))
    ok = sum(r["pass"] for r in RES)
    out = {"pass": ok, "of": len(RES), "seconds": round(time.time() - T0, 1), "seats": SEATS, "arms": arms,
           "basis": "overlap MEASURED (lab draws) against DERIVED t*t/N; lab layout ASSUMED (pools.lab_tiers, one "
                    "banknote level); pool size to deploy OPEN", "checks": RES}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"{ok} of {len(RES)} passed", flush=True)
    sys.exit(0 if ok == len(RES) else 1)
