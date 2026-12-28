import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Silent, fanout_grace
from ecash2 import gf_stage1 as s1

SMALL = dict(n=5, m=7, v=5, u=4)
RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 8
MODES = {
    "stage1_off": (None, True, 0.25),
    "stage1_on_ask_all_grace_0.25": (100_000_000, True, 0.25),
    "stage1_on_ask_all_grace_0": (100_000_000, True, 0.0),
    "stage1_on_ask_n": (100_000_000, False, 0.25),
}

def lab_round(mode):
    floor, ask_all, grace = MODES[mode]
    P = Params(**SMALL, hidden_amounts=True, profile="banknote", stage1_floor=floor, stage1_ask_all=ask_all,
               stage1_grace=grace)
    lab = Lab(P, seats=40, seed=11, stake=20_000_000_000)
    payee = lab.open_account("payee", 0)
    out = []
    for k in range(RUNS):
        w = lab.open_account(f"p{k}", 600_000_000)
        t = time.perf_counter()
        c = w.collect(w.build([{"payee": payee.account, "amount": 200_000_000}], []))
        out.append(time.perf_counter() - t)
        w.advance(c)
    return out

def wait_rule(delays, n, grace):

    P = Params(n=n, m=len(delays), stage1_grace=grace)
    got = []

    def fn(s):
        time.sleep(delays[s])
        return s
    t = time.perf_counter()
    fanout_grace(P, fn, range(len(delays)), lambda: len(got) >= n,
                 lambda s, a, err: got.append(s) if err is None and not isinstance(err, Silent) else None)
    return time.perf_counter() - t

def main():
    t0 = time.time()
    rows = {"runs": RUNS, "lab_round_s": {}, "wait_rule_s": {}}
    for mode in MODES:
        xs = lab_round(mode)
        rows["lab_round_s"][mode] = {"each": [round(x, 3) for x in xs], "median": round(statistics.median(xs), 3),
                                     "mean": round(statistics.mean(xs), 3)}
        print(mode, rows["lab_round_s"][mode], flush=True)

    import random
    rnd = random.Random(3)
    for case, delays in (("even", [0.040 * rnd.lognormvariate(0, 0.25) for _ in range(7)]),
                         ("one_slow_place", [0.040] * 6 + [0.400])):
        r = {"delays_ms": [round(d * 1000) for d in delays],
             "ask_n_first_n_ms": round(sorted(delays)[4] * 1000),
             "ask_n_fixed_5_ms": round(max(delays[:5]) * 1000)}
        for g in (0.25, 0.0):
            r[f"ask_all_grace_{g}_ms"] = round(wait_rule(delays, 5, g) * 1000)
        rows["wait_rule_s"][case] = r
        print(case, r, flush=True)
    rows["secs"] = round(time.time() - t0, 1)
    os.makedirs("results", exist_ok=True)
    json.dump(rows, open("results/stage1_latency_bench.json", "w"), indent=1)
    print(f"done in {rows['secs']} s")

if __name__ == "__main__":
    main()
