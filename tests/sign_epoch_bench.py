import json
import os
import statistics as st
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import Lab, Params, seed_preset

OUT = os.path.join(HERE, "..", "results", "seed", "sign_epoch_bench.json")

def params(on):
    base = seed_preset("intro122")
    kw = {k: v for k, v in base.items() if k not in ("m", "n", "v", "u", "table_cap")}
    return Params(**seed_preset("c32", sign_epoch=on, **kw))

def main():
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    labs = {}
    for on in (False, True):
        P = params(on)
        lab = Lab(P, seats=P.m + P.v + 20, seed=21)
        labs[on] = (lab, None)
    pay, fold = {False: [], True: []}, {False: [], True: []}
    for i in range(rounds):
        for on in ((False, True) if i % 2 == 0 else (True, False)):
            lab, _ = labs[on]
            a = lab.open_account(f"a{i}", 5_000_000)
            b = lab.open_account(f"b{i}", 0)
            cs = []
            for _ in range(2):
                t = time.perf_counter()
                cs.append(a.pay([{"payee": b.account, "amount": 1_000_000}]))
                pay[on].append(time.perf_counter() - t)
            t = time.perf_counter()
            b.pay([], [lab.credit(cs[0], 0), lab.credit(cs[1], 0)])
            fold[on].append(time.perf_counter() - t)
    res = {}
    for k, d in (("pay", pay), ("fold", fold)):
        m0, m1 = st.median(d[False]), st.median(d[True])
        res[k] = {"off_median_s": round(m0, 3), "on_median_s": round(m1, 3), "on_over_off": round(m1 / m0, 3),
                  "off_max_s": round(max(d[False]), 3), "on_max_s": round(max(d[True]), 3), "n": len(d[True])}
        print(k, res[k], flush=True)
    json.dump({"bench": "sign_epoch_bench", "rounds": rounds, "basis": "MEASURED, 2-core lab", "result": res,
               "beside": os.environ.get("BESIDE", "")}, open(OUT, "w"), indent=1)

if __name__ == "__main__":
    main()
