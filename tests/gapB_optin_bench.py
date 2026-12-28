import json, os, statistics, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Lab, Params

N = int(sys.argv[1]) if len(sys.argv) > 1 else 6
arms = {}
for on in (False, True):
    P = Params(n=5, m=7, v=5, u=4, hidden_amounts=True, profile="coin", lawful_optin=on)
    lab = Lab(P, seats=160, seed=11, stake=22_000_000)
    b, c = lab.open_account("bob", 50_000_000), lab.open_account("carol", 0)
    b.pay([{"payee": c.account, "amount": 1_000}])
    arms[on] = (b, c, [])
for k in range(N):
    for on in ((False, True) if k % 2 == 0 else (True, False)):
        b, c, t = arms[on]
        t0 = time.perf_counter()
        b.pay([{"payee": c.account, "amount": 10_000 + k}])
        t.append(time.perf_counter() - t0)
off, on = statistics.median(arms[False][2]), statistics.median(arms[True][2])
r = {"rounds": N, "pay_s_off_median": round(off, 3), "pay_s_on_median": round(on, 3), "on_over_off": round(on / off, 3),
     "basis": "MEASURED, 2-core lab, medians, interleaved; a private (not opted-in) account"}
print(r)
os.makedirs(os.path.join(R0, "results", "gapB"), exist_ok=True)
json.dump(r, open(os.path.join(R0, "results", "gapB", "optin_bench.json"), "w"), indent=1)
