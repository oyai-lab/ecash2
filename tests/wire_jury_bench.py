import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, seed_preset, consortium_check

N = int(sys.argv[1]) if len(sys.argv) > 1 else 6
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "wire_jury_bench.json")
ARMS = {"off": dict(), "jury": dict(wire_jury=256, wire_cap=10_000_000_000, wire_stake_count=True)}
KEYS = ("wire", "wire_check", "open", "payment", "fold")

def timed(f):
    t, p = time.perf_counter(), time.process_time()
    x = f()
    return x, time.perf_counter() - t, time.process_time() - p

def one(arm, seed):
    lab = Lab(Params(**seed_preset("j128", **ARMS[arm])), seats=400, seed=seed)
    out = {}
    w, out["wire"], out["wire_cpu"] = timed(lambda: lab.wire("x", 1_000_000))
    _, out["wire_check"], out["wire_check_cpu"] = timed(lambda: consortium_check(lab.roster, w["wire"], w["quorum"]))
    a, out["open"], out["open_cpu"] = timed(lambda: lab.open_account("a", 5_000_000))
    b = lab.open_account("b", 0)
    lab.roster.slot_wait(a.head["round"] + 1)
    c, out["payment"], out["payment_cpu"] = timed(lambda: a.pay([{"payee": b.account, "amount": 1_000_000}]))
    lab.roster.slot_wait(b.head["round"] + 1)
    _, out["fold"], out["fold_cpu"] = timed(lambda: b.pay([{"payee": a.account, "amount": 100_000}],
                                                           [b.claimed(lab.credit(c, 0))]))
    out["quorum_signatures"] = len(w["quorum"])
    return out

def st(xs):
    s = sorted(xs)
    return {"median": round(statistics.median(s), 4), "p90": round(s[min(len(s) - 1, int(0.9 * len(s)))], 4),
            "max": round(s[-1], 4), "n": len(s)}

def main():
    got = {a: [] for a in ARMS}
    order = list(ARMS)
    for i in range(N):
        for arm in (order if i % 2 == 0 else order[::-1]):
            got[arm].append(one(arm, 700 + i))
            print(arm, i, json.dumps({k: round(v, 3) for k, v in got[arm][-1].items()}), flush=True)
    res = {}
    for arm, rows in got.items():
        res[arm] = {k: st([r[k] for r in rows]) for k in rows[0]}
    res["change_pct_jury_vs_off"] = {k: round(100 * (res["jury"][k]["median"] / res["off"][k]["median"] - 1), 1)
                                     for k in res["off"] if k != "quorum_signatures"}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"runs_an_arm": N, "basis": "MEASURED, 2-core lab, 400 seats, j128, one process, arms alternating",
                   "env": {k: os.environ.get(k) for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}, **res}, f, indent=1)
    print(json.dumps(res["change_pct_jury_vs_off"]))

if __name__ == "__main__":
    main()
