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
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else ["c32", "c64", "c130"]
    outp = sys.argv[3] if len(sys.argv) > 3 else os.path.join("results", "seed", "caught", "bench_caught.json")
    out = {"machine": {"cores": os.cpu_count(), "python": platform.python_version(), "platform": platform.platform()},
           "payments_per_arm": n, "order": "random.Random(3808), drawn afresh each round", "presets": {}}
    for name in names:
        rng = random.Random(3808)
        arms = {"plain": sb.arm(Params(**seed_preset(name))),
                "convict": sb.arm(Params(**seed_preset(name, payer_convict=True))),
                "caught": sb.arm(Params(**seed_preset(name, payer_convict=True, caught_close=True)))}
        for _ in range(n):
            order = list(arms)
            rng.shuffle(order)
            for k in order:
                sb.one(arms[k])
        res = {k: {m: sb.summary(st[m]) for m in MS} for k, st in arms.items()}
        for a, b in (("caught", "convict"), ("caught", "plain"), ("convict", "plain")):
            for t in ("median", "p90"):
                res[f"{a}_vs_{b}_{t}"] = {m: round(res[a][m][t] / res[b][m][t] - 1, 4) for m in MS}
        res["cores_per_payment_caught"] = round(res["caught"]["pay_cpu"]["median"] / res["caught"]["pay_wall"]["median"], 3)
        res["cores_per_payment_plain"] = round(res["plain"]["pay_cpu"]["median"] / res["plain"]["pay_wall"]["median"], 3)
        out["presets"][name] = res
        print(name, json.dumps({k: v for k, v in res.items() if "_median" in k or "cores" in k}), flush=True)
        os.makedirs(os.path.dirname(outp) or ".", exist_ok=True)
        with open(outp, "w") as f:
            json.dump(out, f, indent=1)

if __name__ == "__main__":
    main()
