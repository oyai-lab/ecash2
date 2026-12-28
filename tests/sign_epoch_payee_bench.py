import json, os, statistics, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import Lab, Params, seed_preset

K = int(sys.argv[1]) if len(sys.argv) > 1 else 6
OUT = os.path.join(HERE, "..", "results", "seed", "sign_epoch_payee_bench.json")
extra = dict(hidden_amounts=True, profile="coin", call_timeout=120.0)
labs = {}
for arm in ("off", "on"):
    P = Params(**seed_preset("intro122", sign_epoch=arm == "on", **extra))
    lab = Lab(P, seats=400, seed=31, stake=10 ** 12)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000}])
    labs[arm] = (a, b, [], [])
    print(arm, "built", flush=True)
for i in range(K):
    for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
        a, b, ts, ps = labs[arm]
        t = time.perf_counter()
        c = a.pay([{"payee": b.account, "amount": 1_000}])
        ps.append(time.perf_counter() - t)
        t = time.perf_counter()
        v = b.deliver_early(c, 0, 1_000)
        ts.append(time.perf_counter() - t)
        print(arm, i, f"pay {ps[-1]:.3f} payee {ts[-1]:.3f}", v, flush=True)
res = {arm: {"payee_median_s": round(statistics.median(ts), 4), "payee_all_s": [round(x, 4) for x in ts],
             "pay_median_s": round(statistics.median(ps), 4)} for arm, (_, _, ts, ps) in labs.items()}
res["payee_on_over_off"] = round(res["on"]["payee_median_s"] / res["off"]["payee_median_s"], 3)
res["pay_on_over_off"] = round(res["on"]["pay_median_s"] / res["off"]["pay_median_s"], 3)
res["rounds"], res["basis"] = K, "MEASURED, 2-core lab, arms alternating, intro122, 400 seats, hidden (coin)"
print(json.dumps(res, indent=1))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(res, open(OUT, "w"), indent=1)
