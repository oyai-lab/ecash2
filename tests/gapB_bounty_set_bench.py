import json, os, statistics, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, seed_preset

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "bounty_set_bench.json")
labs = {}
for on in (False, True):
    P = Params(**seed_preset("c32", withdrawal_fund=True, fund_seed=10 ** 9, fund_payouts=True, payer_convict=True, payer_burn=not on, bounty_set=10 ** 8 if on else 0))
    lab = Lab(P, seats=200, seed=12)
    labs[on] = (lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0))
pay, fold = {False: [], True: []}, {False: [], True: []}
for i in range(N):
    for on in ((False, True) if i % 2 == 0 else (True, False)):
        lab, a, b = labs[on]
        if a.head.get("round") is not None:
            lab.roster.slot_wait(a.head["round"] + 1)
        t = time.perf_counter()
        x = a.pay([{"payee": b.account, "amount": 1000}])
        t1 = time.perf_counter()
        b.pay([], [lab.credit(x, 0)])
        t2 = time.perf_counter()
        pay[on].append(t1 - t)
        fold[on].append(t2 - t1)
res = {k: {"off_ms": statistics.median(d[False]) * 1e3, "on_ms": statistics.median(d[True]) * 1e3,
           "on_over_off": statistics.median(d[True]) / statistics.median(d[False])} for k, d in (("pay", pay), ("fold", fold))}
res["n_per_arm"] = N
res["basis"] = "MEASURED, 2-core cloud container, alone, interleaved"
print(json.dumps(res, indent=1))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(res, open(OUT, "w"), indent=1)
