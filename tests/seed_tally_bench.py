import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally
from ecash2.core import Lab, Params, seed_preset

N = int(sys.argv[1]) if len(sys.argv) > 1 else 6
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_tally_bench.json")
ARMS = {"off": dict(), "tally": dict(miss_tally=True)}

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
    if arm == "tally":
        heads = []
        for i in range(5):
            x = lab.open_account(f"x{i}", 2_000_000)
            lab.roster.slot_wait(x.head["round"] + 1)
            heads.append(x.head)
        P = lab.P
        cnt = {}
        for h in heads:
            for places, _t in misstally.juries(P, lab.roster, h):
                for s in places:
                    cnt[s] = cnt.get(s, 0) + 1
        q = max(cnt, key=lambda s: (cnt[s], s))
        lab.set_behavior([q], "silent")
        t = time.perf_counter()
        sts = [(h, misstally.statements(lab, h)) for h in heads]
        out["statements_s"] = time.perf_counter() - t
        out["statements"] = sum(len(v) for _h, v in sts)
        t = time.perf_counter()
        for h, v in sts:
            lab.tally_send(h, v)
        proven = lab.tally_close()
        out["tally_s"] = time.perf_counter() - t
        out["proven"] = len(proven.get(q, []))
        out["tally_per_pair_s"] = out["tally_s"] / max(1, out["proven"])
        ev = proven[q][0]
        h0 = lab.roster.tally_book.heads()[tuple(ev["slot"])]
        t = time.perf_counter()
        assert misstally.proof_ok(P, lab.roster, ev, h0) is None
        out["proof_check_s"] = time.perf_counter() - t
        jury = misstally.jury_of(P, lab.roster, h0, q)[0]
        out["proof_bytes_packed"] = 32 + 1 + (len(jury) + 7) // 8 + 96
        out["statement_bytes_packed"] = 32 + 1 + 1 + 96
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
    res["change_pct_tally_vs_off"] = {k: round(100 * (res["tally"][k]["median"] / res["off"][k]["median"] - 1), 1)
                                     for k in ("payment", "fold")}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"runs_an_arm": N, "basis": "MEASURED, 2-core lab, c32, 160 seats, arms alternating",
                   "env": {k: os.environ.get(k) for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}, **res}, f, indent=1)
    print(json.dumps(res["change_pct_tally_vs_off"]), json.dumps({k: res["tally"][k]["median"] for k in res["tally"]}))

if __name__ == "__main__":
    main()
