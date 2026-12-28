import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, seed_preset

BASE = dict(hidden_amounts=True, profile="coin", call_timeout=120.0, signer_no_proof=True)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_echo_design_bench.json")

def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]

def summary(xs):
    return {"median": round(statistics.median(xs), 4), "p90": round(q(xs, 90), 4), "max": round(max(xs), 4),
            "n": len(xs)}

def arm(P):
    lab = Lab(P, seats=320, seed=7, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    st = {"a": a, "b": b, "pay_wall": [], "pay_cpu": [], "fold_wall": [], "fold_cpu": []}
    c = a.pay([{"payee": b.account, "amount": 10_000}])
    b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    return st

def one(st):
    a, b = st["a"], st["b"]
    t, u = time.perf_counter(), time.process_time()
    c = a.pay([{"payee": b.account, "amount": 10_000}])
    st["pay_wall"].append(time.perf_counter() - t)
    st["pay_cpu"].append(time.process_time() - u)
    t, u = time.perf_counter(), time.process_time()
    b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    st["fold_wall"].append(time.perf_counter() - t)
    st["fold_cpu"].append(time.process_time() - u)

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else ["c32"]
    out = {"payments_an_arm": n, "basis": "MEASURED, one process, 2-core lab, arms alternating", "presets": {}}
    for name in names:
        arms = {j: arm(Params(**seed_preset(name, signers=j, **BASE))) for j in ("v3933", "v3950")}
        for i in range(n):
            for j in (("v3933", "v3950") if i % 2 == 0 else ("v3950", "v3933")):
                one(arms[j])
        r = {j: {k: summary(st[k]) for k in ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")} for j, st in arms.items()}
        r["v3950_vs_v3933_median_pct"] = {k: round(100 * (statistics.median(arms["v3950"][k]) /
                                                          statistics.median(arms["v3933"][k]) - 1), 1)
                                          for k in ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")}
        out["presets"][name] = r
        print(name, json.dumps(r), flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)

if __name__ == "__main__":
    main()
