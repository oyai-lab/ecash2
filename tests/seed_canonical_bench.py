import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, seed_preset

PRESET = sys.argv[1] if len(sys.argv) > 1 else "c32"
K = int(sys.argv[2]) if len(sys.argv) > 2 else 6
SEATS = int(sys.argv[3]) if len(sys.argv) > 3 else 200
LOT = len(sys.argv) > 4 and sys.argv[4] == "lot"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
                   f"seed_canonical{'_lot' if LOT else ''}_bench_{PRESET.replace(':', '_')}.json")

def P_of(on):
    name, _, jury = PRESET.partition(":")
    if LOT:
        return Params(**seed_preset(name, signers=jury or None, chain_seed=True, canonical_jury=True, seat_lot=on,
                                    distinct_nodes=True))
    return Params(**seed_preset(name, signers=jury or None, chain_seed=True, canonical_jury=on))

LABS = {}

def one(on, seed):

    if on not in LABS:
        lab = Lab(P_of(on), seats=SEATS, seed=31, stake=10 ** 12)
        a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
        a.pay([{"payee": b.account, "amount": 1_000}])
        LABS[on] = (lab, a, b)
    lab, a, b = LABS[on]
    t = time.perf_counter()
    c = a.pay([{"payee": b.account, "amount": 1_000}])
    tp = time.perf_counter() - t
    t = time.perf_counter()
    b.pay([], [lab.credit(c, 0)])
    tf = time.perf_counter() - t
    link_bytes = sum(len(bytes.fromhex(v["link"])) for v in c.sigs.values() if isinstance(v, dict) and "link" in v)
    return tp, tf, link_bytes, len(c.sigs)

def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))]

if __name__ == "__main__":
    arms = {"off": {"pay": [], "fold": [], "link": []}, "on": {"pay": [], "fold": [], "link": []}}
    t0 = time.time()
    for i in range(K):
        for name in (("off", "on") if i % 2 == 0 else ("on", "off")):
            tp, tf, lb, ns = one(name == "on", 100 + i)
            arms[name]["pay"].append(tp)
            arms[name]["fold"].append(tf)
            arms[name]["link"].append(lb / max(1, ns))
            print(f"{name} {i}: payment {tp:.3f} s, fold {tf:.3f} s, link bytes a signature {lb / max(1, ns):.0f}",
                  flush=True)
    res = {"bench": "seed_canonical_lot_bench" if LOT else "seed_canonical_bench", "preset": PRESET, "per_arm": K, "seats": SEATS, "basis": "MEASURED, one-process lab",
           "seconds": round(time.time() - t0, 1)}
    for name, d in arms.items():
        res[name] = {"payment_median_s": round(statistics.median(d["pay"]), 4), "payment_p90_s": round(q(d["pay"], 0.9), 4),
                     "fold_median_s": round(statistics.median(d["fold"]), 4), "fold_p90_s": round(q(d["fold"], 0.9), 4),
                     "link_bytes_per_signature": round(statistics.median(d["link"]), 1)}
    for k in ("payment_median_s", "fold_median_s"):
        res[f"{k}_change_pct"] = round(100 * (res["on"][k] / res["off"][k] - 1), 1)
    print(json.dumps(res, indent=1))
    with open(OUT, "w") as f:
        json.dump(res, f, indent=1)
