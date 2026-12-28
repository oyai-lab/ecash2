import json
import os
import platform
import random
import statistics
import sys

sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
from ecash2.core import Params, SEED_PRESETS, seed_preset
import seed_bench as sb

MS = ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 48
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else list(SEED_PRESETS)
    outp = sys.argv[3] if len(sys.argv) > 3 else os.path.join("results", "seed", "bench_random", "bench_random.json")
    out = {"machine": {"cores": os.cpu_count(), "python": platform.python_version(), "platform": platform.platform()},
           "payments_per_arm": n, "order": "random.Random(3791), drawn afresh each round", "presets": {}}
    for name in names:
        rng = random.Random(3791)
        arms = {"off": sb.arm(Params(**{k: v for k, v in SEED_PRESETS[name].items() if k in ("m", "n", "v", "u")})),
                "on": sb.arm(Params(**seed_preset(name))),
                "full": sb.arm(Params(**seed_preset(name, distinct_nodes=True, miss_reports=(name == "c64"))))}
        pos = {k: [] for k in arms}
        for _ in range(n):
            order = list(arms)
            rng.shuffle(order)
            for i, k in enumerate(order):
                sb.one(arms[k])
                pos[k].append(i)
        res = {k: {m: sb.summary(st[m]) for m in MS} for k, st in arms.items()}
        for a in ("on", "full"):
            for t in ("median", "p90", "p99"):
                res[f"{a}_vs_off_{t}"] = {m: round(res[a][m][t] / res["off"][m][t] - 1, 4) for m in MS}
        res["pay_wall_median_by_position"] = {
            k: {str(i): round(statistics.median([w for w, j in zip(arms[k]["pay_wall"], pos[k]) if j == i]), 4)
                for i in range(len(arms)) if any(j == i for j in pos[k])} for k in arms}
        out["presets"][name] = res
        print(name, json.dumps({k: v for k, v in res.items() if "vs_off_median" in k}), flush=True)
        os.makedirs(os.path.dirname(outp) or ".", exist_ok=True)
        with open(outp, "w") as f:
            json.dump(out, f, indent=1)

if __name__ == "__main__":
    main()
