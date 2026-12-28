import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, default_params
from ecash2.desk import Desk

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "counter_hidden_timing.json")

def run(hidden):
    P = default_params(counter_hidden=hidden, counter_cap_usd=1)
    lab = Lab(P, seats=400, seed=61)
    a = lab.open_account("alice", 5_000_000)
    e = lab.open_account("emile", 0, cur="EUR")
    d = Desk(lab)
    d._ready(a)
    t = time.perf_counter()
    _, lo, _ = d.pay_across(a, "USD", e.account, "EUR", 100_000)
    inst = (time.perf_counter() - t) * 1000
    d._ready(a)
    t = time.perf_counter()
    _, lo2, _ = d.pay_across(a, "USD", e.account, "EUR", 300_000)
    wait = (time.perf_counter() - t) * 1000
    assert lo is not None and lo2 is None and d.waiting[0].bid is not None, (lo, lo2, d.waiting[0].why)
    return inst, wait

if __name__ == "__main__":
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    r = {h: {"instant": [], "waiting": []} for h in (False, True)}
    t0 = time.time()
    for _ in range(rounds):
        for h in (False, True):
            i, w = run(h)
            r[h]["instant"].append(i)
            r[h]["waiting"].append(w)
    res = {"rounds": rounds, "basis": "MEASURED, 2-core lab", "seconds": round(time.time() - t0)}
    for k in ("instant", "waiting"):
        on, off = statistics.median(r[True][k]), statistics.median(r[False][k])
        res[k] = {"hidden_ms": round(on, 1), "open_ms": round(off, 1), "ratio": round(on / off, 3)}
        print(f"{k}: hidden {on:.1f} ms, open {off:.1f} ms, ratio {on / off:.3f}")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w"), indent=1)
