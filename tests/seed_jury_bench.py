import json
import os
import platform
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import Lab, Params, SEED_PRESETS, seed_preset
import seed_bench as sb

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_jury_bench.json")
M = ("pay_wall", "pay_cpu", "fold_wall", "fold_cpu")

def arm(P):
    lab = Lab(P, seats=320, seed=31, stake=10 ** 12)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    st = {"lab": lab, "a": a, "b": b, "pay_wall": [], "pay_cpu": [], "fold_wall": [], "fold_cpu": []}
    for _ in range(2):
        c = a.pay([{"payee": b.account, "amount": 1_000}])
        b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    return st

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 16
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else ["c128", "c64", "c32"]
    out = {"machine": {"cores": os.cpu_count(), "python": platform.python_version(), "platform": platform.platform()},
           "payments_per_arm": n, "presets": {}}
    for name in names:
        sizes = {k: v for k, v in SEED_PRESETS[name].items() if k in ("v", "u")}
        arms = {"off128": arm(Params(m=128, n=86, **sizes)),
                "on128": arm(Params(**seed_preset(name, signers="v3933"))),
                "on35": arm(Params(**seed_preset(name)))}
        for _ in range(n):
            for k in arms:
                sb.one(arms[k])
        res = {k: {m: sb.summary(st[m]) for m in M} for k, st in arms.items()}
        for x, y in (("on128", "off128"), ("on128", "on35")):
            for t in ("median", "p90"):
                res[f"{x}_vs_{y}_{t}"] = {m: round(res[x][m][t] / res[y][m][t] - 1, 4) for m in M}
        out["presets"][name] = res
        print(name, "switches", json.dumps(res["on128_vs_off128_median"]), "jury", json.dumps(res["on128_vs_on35_median"]),
              json.dumps({k: (res[k]["pay_wall"]["median"], res[k]["fold_wall"]["median"]) for k in arms}), flush=True)
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w") as f:
            json.dump(out, f, indent=1)

if __name__ == "__main__":
    main()
