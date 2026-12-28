import json
import os
import platform
import random
import sys

sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
from ecash2.core import Params, SEED_PRESETS, seed_preset
import seed_bench as sb

MS = ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 48
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else list(SEED_PRESETS)
    outp = sys.argv[3] if len(sys.argv) > 3 else os.path.join("results", "seed", "l50", "bench_l50.json")
    out = {"machine": {"cores": os.cpu_count(), "python": platform.python_version(), "platform": platform.platform()},
           "payments_per_arm": n, "order": "random.Random(1437), drawn afresh each round", "presets": {}}
    for name in names:
        rng = random.Random(1437)
        arms = {"off": sb.arm(Params(**{k: v for k, v in SEED_PRESETS[name].items() if k in ("m", "n", "v", "u")})),
                "on": sb.arm(Params(**seed_preset(name))),
                "l50": sb.arm(Params(**seed_preset(name, seed_stale_bound=1, seed_resign=True)))}
        for _ in range(n):
            order = list(arms)
            rng.shuffle(order)
            for k in order:
                sb.one(arms[k])
        res = {k: {m: sb.summary(st[m]) for m in MS} for k, st in arms.items()}
        for a, b in (("l50", "on"), ("l50", "off"), ("on", "off")):
            for t in ("median", "p90", "p99"):
                res[f"{a}_vs_{b}_{t}"] = {m: round(res[a][m][t] / res[b][m][t] - 1, 4) for m in MS}
        out["presets"][name] = res
        print(name, json.dumps({k: v for k, v in res.items() if k.endswith("_median")}), flush=True)
        os.makedirs(os.path.dirname(outp) or ".", exist_ok=True)
        with open(outp, "w") as f:
            json.dump(out, f, indent=1)

if __name__ == "__main__":
    main()
