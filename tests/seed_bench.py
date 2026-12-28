import json
import os
import platform
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, SEED_PRESETS, seed_preset

FULL = os.environ.get("ECASH2_SEED_BENCH_FULL", "") == "1"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
                   "seed_bench_full.json" if FULL else "seed_bench.json")

def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]

def summary(xs):
    return {"median": round(statistics.median(xs), 4), "p90": round(q(xs, 90), 4), "p99": round(q(xs, 99), 4),
            "max": round(max(xs), 4), "n": len(xs)}

def arm(P):
    lab = Lab(P, seats=200, seed=31, stake=10 ** 12)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    st = {"lab": lab, "a": a, "b": b, "pay_wall": [], "pay_cpu": [], "fold_wall": [], "fold_cpu": []}
    for _ in range(2):
        c = a.pay([{"payee": b.account, "amount": 1_000}])
        b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    return st

def one(st):
    a, b = st["a"], st["b"]
    t, u = time.perf_counter(), time.process_time()
    c = a.pay([{"payee": b.account, "amount": 1_000}])
    st["pay_wall"].append(time.perf_counter() - t)
    st["pay_cpu"].append(time.process_time() - u)
    t, u = time.perf_counter(), time.process_time()
    b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    st["fold_wall"].append(time.perf_counter() - t)
    st["fold_cpu"].append(time.process_time() - u)

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else list(SEED_PRESETS)
    out = {"machine": {"cores": os.cpu_count(), "python": platform.python_version(), "platform": platform.platform()},
           "payments_per_arm": n, "presets": {}}
    for name in names:
        on = Params(**seed_preset(name))
        off = Params(**{k: v for k, v in SEED_PRESETS[name].items() if k in ("m", "n", "v", "u")})
        arms = {"off": arm(off), "on": arm(on)}
        if FULL:
            arms["full"] = arm(Params(**seed_preset(name, distinct_nodes=True, miss_reports=(name == "c64"))))
        for _ in range(n):
            for k in arms:
                one(arms[k])
        res = {k: {m: summary(st[m]) for m in ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")} for k, st in arms.items()}
        res["on_vs_off_median"] = {m: round(res["on"][m]["median"] / res["off"][m]["median"] - 1, 4)
                                   for m in ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")}
        res["on_vs_off_p90"] = {m: round(res["on"][m]["p90"] / res["off"][m]["p90"] - 1, 4)
                                for m in ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")}
        if FULL:
            for t in ("median", "p90"):
                res[f"full_vs_off_{t}"] = {m: round(res["full"][m][t] / res["off"][m][t] - 1, 4)
                                          for m in ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")}
                res[f"full_vs_on_{t}"] = {m: round(res["full"][m][t] / res["on"][m][t] - 1, 4)
                                         for m in ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")}
        out["presets"][name] = res
        print(name, json.dumps(res["on_vs_off_median"]), json.dumps({k: res[k]["pay_wall"]["median"] for k in arms}),
              flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)

if __name__ == "__main__":
    main()
