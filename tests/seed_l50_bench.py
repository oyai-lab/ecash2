import json
import os
import platform
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, SEED_PRESETS, seed_preset

M = ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")

def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]

def summary(xs):
    return {"median": round(statistics.median(xs), 4), "p90": round(q(xs, 90), 4), "p99": round(q(xs, 99), 4),
            "max": round(max(xs), 4), "n": len(xs)}

def arm(P):
    lab = Lab(P, seats=200, seed=31, stake=10 ** 12)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    st = {"lab": lab, "a": a, "b": b, "pay_wall": [], "pay_cpu": [], "fold_wall": [], "fold_cpu": [], "errors": 0}
    for _ in range(2):
        c = a.pay([{"payee": b.account, "amount": 1_000}])
        b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    return st

def one(st):
    a, b = st["a"], st["b"]
    try:
        t, u = time.perf_counter(), time.process_time()
        c = a.pay([{"payee": b.account, "amount": 1_000}])
        st["pay_wall"].append(time.perf_counter() - t)
        st["pay_cpu"].append(time.process_time() - u)
        t, u = time.perf_counter(), time.process_time()
        b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
        st["fold_wall"].append(time.perf_counter() - t)
        st["fold_cpu"].append(time.process_time() - u)
    except Exception as e:
        st["errors"] += 1
        st.setdefault("error_text", []).append(str(e)[:200])

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else ["c64", "c32", "c128"]
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "bench_l50",
                            f"bench_{'_'.join(names)}.json")
    out = {"machine": {"cores": os.cpu_count(), "python": platform.python_version(), "platform": platform.platform()},
           "payments_per_arm": n, "presets": {}}
    for name in names:
        arms = {
            "off": arm(Params(**seed_preset(name))),
            "l50": arm(Params(**seed_preset(name, seed_stale_bound=1, seed_resign=True))),
            "all": arm(Params(**seed_preset(name, seed_stale_bound=1, seed_resign=True, fold_release=True,
                                            distinct_nodes=True))),
        }
        t0 = time.time()
        for _ in range(n):
            for k in arms:
                one(arms[k])
        res = {k: {m: summary(st[m]) for m in M if st[m]} for k, st in arms.items()}
        for k, st in arms.items():
            res[k]["errors"] = st["errors"]
            if st.get("error_text"):
                res[k]["error_text"] = st["error_text"][:3]
            res[k]["resigned"] = getattr(st["a"], "resigns", None)
        for k in ("l50", "all"):
            for t in ("median", "p90"):
                res[f"{k}_vs_off_{t}"] = {m: round(res[k][m][t] / res["off"][m][t] - 1, 4) for m in M
                                          if m in res[k] and m in res["off"]}
        res["seconds"] = round(time.time() - t0, 1)
        out["presets"][name] = res
        print(name, json.dumps(res["l50_vs_off_median"]), json.dumps(res["all_vs_off_median"]),
              json.dumps({k: res[k].get("pay_wall", {}).get("median") for k in arms}),
              json.dumps({k: arms[k]["errors"] for k in arms}), flush=True)
        with open(out_path, "w") as f:
            json.dump(out, f, indent=1)

if __name__ == "__main__":
    main()
