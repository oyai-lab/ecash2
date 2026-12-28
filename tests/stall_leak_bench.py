import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import miss
from ecash2.core import Lab, Params, seed_preset

N = int(sys.argv[1]) if len(sys.argv) > 1 else 6
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "stall_leak_bench.json")
ARMS = {"off": dict(miss_reports=True), "leak": dict(miss_reports=True, stall_leak=True)}

def one(arm, seed):
    lab = Lab(Params(**seed_preset("c32", **ARMS[arm])), seats=160, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    lab.roster.slot_wait(a.head["round"] + 1)
    t = time.perf_counter()
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    pw = time.perf_counter() - t
    lab.roster.slot_wait(b.head["round"] + 1)
    t = time.perf_counter()
    b.pay([{"payee": a.account, "amount": 100_000}], [b.claimed(lab.credit(c, 0))])
    fw = time.perf_counter() - t
    out = {"payment": pw, "fold": fw}
    if arm == "leak":
        heads = []
        for i in range(5):
            x = lab.open_account(f"x{i}", 2_000_000)
            lab.roster.slot_wait(x.head["round"] + 1)
            heads.append(x.head)
        lab.set_behavior(random.Random(seed).sample([c.seat for c in lab.checkers], 40), "silent")
        t = time.perf_counter()
        items = [(r, h) for h in heads for r in [miss.report(lab, h)] if r is not None]
        out["records_s"] = time.perf_counter() - t
        t = time.perf_counter()
        lab.fold_misses(items)
        out["fold_records_s"] = time.perf_counter() - t
        t = time.perf_counter()
        burned = lab.stall_leak_epoch()
        out["leak_step_s"] = time.perf_counter() - t
        out["seats_leaked"] = len(burned)
    return out

def st(xs):
    s = sorted(xs)
    return {"median": round(statistics.median(s), 4), "p90": round(s[min(len(s) - 1, int(0.9 * len(s)))], 4),
            "max": round(s[-1], 4), "n": len(s)}

def main():
    got = {a: [] for a in ARMS}
    for i in range(N):
        for arm in (list(ARMS) if i % 2 == 0 else list(ARMS)[::-1]):
            got[arm].append(one(arm, 800 + i))
            print(arm, i, json.dumps({k: round(v, 4) for k, v in got[arm][-1].items()}), flush=True)
    res = {a: {k: st([r[k] for r in rows]) for k in rows[0]} for a, rows in got.items()}
    res["change_pct_leak_vs_off"] = {k: round(100 * (res["leak"][k]["median"] / res["off"][k]["median"] - 1), 1)
                                     for k in ("payment", "fold")}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"runs_an_arm": N, "basis": "MEASURED, 2-core lab, c32 with miss reports, 160 seats, arms alternating",
                   "env": {k: os.environ.get(k) for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}, **res}, f, indent=1)
    print(json.dumps(res["change_pct_leak_vs_off"]), json.dumps({k: res["leak"][k]["median"] for k in res["leak"]}))

if __name__ == "__main__":
    main()
