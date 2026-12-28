import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params
from ecash2 import gf_stage1 as s1

RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 6
SLOW = 0.4

def main():
    P = Params(n=5, m=7, v=5, u=4, hidden_amounts=True, profile="banknote")
    lab = Lab(P, seats=40, seed=11, stake=20_000_000_000)
    s1.GFNet(lab)
    payee = lab.open_account("payee", 0)
    rows = {"runs": RUNS, "slow_s": SLOW, "grace_s": P.stage1_grace, "query_timeout_s": P.query_timeout, "round_s": {}}
    cases = {"all prompt": None, "last place slow": (-1, "both"), "first place slow": (0, "both"),
             "first place slow to sign only": (0, "sign"), "first place slow to answer queries only": (0, "query")}
    got = {c: [] for c in cases}
    for k in range(RUNS):
        for case, how in cases.items():
            w = lab.open_account(f"p{k}{case}", 600_000_000)
            undo = []
            if how:
                ch = lab.net.checkers[lab.places(w)[how[0]]]
                for m in (("sign", "query") if how[1] == "both" else (how[1],)):
                    def late(*a, real=getattr(ch, m), **kw):
                        time.sleep(SLOW)
                        return real(*a, **kw)
                    setattr(ch, m, late)
                    undo.append((ch, m))
            t = time.perf_counter()
            w.collect(w.build([{"payee": payee.account, "amount": 200_000_000}], []))
            got[case].append(time.perf_counter() - t)
            time.sleep(1.5)
            for ch, m in undo:
                delattr(ch, m)
    for case, xs in got.items():
        rows["round_s"][case] = {"median": round(statistics.median(xs), 3), "each": [round(x, 3) for x in xs]}
        print(case, rows["round_s"][case], flush=True)
    json.dump(rows, open("results/slow_place_bench.json", "w"), indent=1)

if __name__ == "__main__":
    main()
