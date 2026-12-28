import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import Lab, Params, seed_preset

N = int(sys.argv[1]) if len(sys.argv) > 1 else 8
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_head_release_bench.json")

def P_of(on, released):
    return Params(**seed_preset("c64", signers="v3933", payer_convict=True, head_convict=True, head_release_check=on,
                                fold_release=released, round_release=released))

def move_once(lab):
    real, left = core.Wallet.collect, [1]

    def collect(w, req, *a, **k):
        if left[0] > 0 and w.roster is lab.roster:
            left[0] -= 1
            w.roster.slot_wait(w.roster.slot_round() + 1)
        return real(w, req, *a, **k)
    return real, collect

def one(on, released, seed):
    lab = Lab(P_of(on, released), seats=320, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 2_000_000}])
    folds = [b.claimed(lab.credit(c, 0))] if released else []
    real = None
    if released:
        real, core.Wallet.collect = move_once(lab)
    try:
        t, p = time.perf_counter(), time.process_time()
        payer, payee = (b, a) if released else (a, b)
        cert = payer.pay([{"payee": payee.account, "amount": 100_000}], folds)
        wall, cpu = time.perf_counter() - t, time.process_time() - p
    finally:
        if real is not None:
            core.Wallet.collect = real
    rels = sum(len(f.get("releases") or []) for f in (cert.folds or []) if isinstance(f, dict))
    return wall, cpu, rels

def stats(xs):
    return {"median": round(statistics.median(xs), 3), "max": round(max(xs), 3), "n": len(xs)}

def main():
    res = {}
    for kind, released in (("plain", False), ("released", True)):
        arms = {False: ([], [], []), True: ([], [], [])}
        for i in range(N):
            for on in ((False, True) if i % 2 == 0 else (True, False)):
                w, c, r = one(on, released, 100 + i)
                arms[on][0].append(w)
                arms[on][1].append(c)
                arms[on][2].append(r)
        off, on = arms[False], arms[True]
        res[kind] = {"off_wall_s": stats(off[0]), "on_wall_s": stats(on[0]), "off_cpu_s": stats(off[1]),
                     "on_cpu_s": stats(on[1]), "releases_carried_on": sorted(set(on[2])),
                     "wall_median_change_pct": round(100 * (statistics.median(on[0]) / statistics.median(off[0]) - 1), 1),
                     "cpu_median_change_pct": round(100 * (statistics.median(on[1]) / statistics.median(off[1]) - 1), 1)}
        print(kind, json.dumps(res[kind]), flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"payments_an_arm": N, "basis": "MEASURED, 2-core lab, one process, arms alternating", **res}, f,
                  indent=1)

if __name__ == "__main__":
    main()
