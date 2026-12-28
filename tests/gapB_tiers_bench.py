import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import Lab, default_params

D = 1_000_000
OUT = os.path.join(HERE, "..", "results", "gapB", "tiers_bench.json")

def setup(name):
    if name == "intro126":
        P = default_params(call_timeout=60.0, epoch_seconds=60.0)
    else:
        P = default_params(hidden_amounts=True, hidden_tiers=True, compact_proofs=True, profile="tiers_2800",
                           call_timeout=60.0, epoch_seconds=60.0)
    L = Lab(P, seats=300, seed=31, stake=20_000 * D)
    kind = "wire" if name == "tiers_wire" else "coin"
    a = L.open_account("a", 100_000 * D, kind=kind) if name != "intro126" else L.open_account("a", 100_000 * D)
    b = L.open_account("b", 0, kind=kind) if name != "intro126" else L.open_account("b", 0)
    return L, a, b

def main():
    arms = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    names = ("intro126", "tiers_coin", "tiers_wire")
    labs = {n: setup(n) for n in names}
    res = {n: {k: [] for k in ("pay5", "fold5", "pay500", "fold500")} for n in names}
    for r in range(arms):
        for n in (names if r % 2 == 0 else names[::-1]):
            L, a, b = labs[n]
            for amt, tag in ((5 * D, "5"), (500 * D, "500")):
                t = time.perf_counter()
                x = a.pay([{"payee": b.account, "amount": amt}])
                res[n]["pay" + tag].append(time.perf_counter() - t)
                t = time.perf_counter()
                b.pay([], [L.credit(x, 0)])
                res[n]["fold" + tag].append(time.perf_counter() - t)
            print(r, n, {k: round(v[-1], 2) for k, v in res[n].items()}, flush=True)
    med = {n: {k: round(statistics.median(v), 3) for k, v in d.items()} for n, d in res.items()}
    ratio = {n: {k: round(med[n][k] / med["intro126"][k], 3) for k in med[n]} for n in names}
    with open(OUT, "w") as f:
        json.dump({"arms": arms, "median_s": med, "ratio_to_intro126": ratio, "raw": res,
                   "note": "MEASURED, 2-core lab, beside the full suite (one core)"}, f, indent=1)
    print(json.dumps({"median_s": med, "ratio": ratio}, indent=1))

if __name__ == "__main__":
    main()
