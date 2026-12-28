import json
import os
import statistics as st
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import Lab, Params, seed_preset

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 4
OUT = os.path.join(HERE, "..", "results", "seed", "seed_stake_life_bench.json")
ARMS = {"on": {}, "off": dict(evidence_lock=False, credit_life=False, payee_lifetime=False)}
labs, T = {}, {k: {"pay": [], "payee": [], "fold": []} for k in ARMS}
for k, more in ARMS.items():
    P = Params(**seed_preset("intro122", **more))
    lab = Lab(P, seats=200, seed=7)
    labs[k] = (lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0))
for i in range(ROUNDS):
    for k in (("on", "off") if i % 2 == 0 else ("off", "on")):
        lab, a, b = labs[k]
        cs = []
        for _ in range(2):
            t = time.perf_counter()
            cs.append(a.pay([{"payee": b.account, "amount": 1_000_000}]))
            T[k]["pay"].append(time.perf_counter() - t)
            t = time.perf_counter()
            assert b.deliver_early(cs[-1], 0, 1_000_000) == "deliver"
            T[k]["payee"].append(time.perf_counter() - t)
        t = time.perf_counter()
        b.pay([], [lab.credit(c, 0) for c in cs])
        T[k]["fold"].append(time.perf_counter() - t)
        print(i, k, {x: round(v[-1], 3) for x, v in T[k].items()}, flush=True)

def summ(v):
    v = sorted(v)
    return {"n": len(v), "median_s": round(st.median(v), 3), "max_s": round(v[-1], 3)}

res = {k: {x: summ(v) for x, v in d.items()} for k, d in T.items()}
for x in ("pay", "payee", "fold"):
    res["ratio_" + x] = round(res["on"][x]["median_s"] / res["off"][x]["median_s"], 3)
res["basis"] = "MEASURED, 2-core cloud lab, one process; an attack pass ran on the same 2 cores (under load)"
print(json.dumps(res, indent=1))
json.dump(res, open(OUT, "w"), indent=1)
