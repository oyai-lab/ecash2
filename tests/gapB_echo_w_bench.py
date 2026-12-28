import json, os, statistics, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Lab, Params, seed_preset

N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
SEATS = int(sys.argv[2]) if len(sys.argv) > 2 else 400
base = Params(**seed_preset("intro126"))
W = {"w_delta": -1.0, "w_delta_plus_50ms": base.delta + 0.05, "w_delta_plus_skew": base.delta + base.clock_skew + 0.01}
arms = {}
for name, w in W.items():
    P = Params(**seed_preset("intro126", echo_w=w))
    lab = Lab(P, seats=SEATS, seed=11, stake=22_000_000)
    b, c = lab.open_account("bob", 50_000_000), lab.open_account("carol", 0)
    b.pay([{"payee": c.account, "amount": 1_000}])
    arms[name] = (lab, b, c, [], [])
names = list(W)
for k in range(N):
    for name in (names if k % 2 == 0 else names[::-1]):
        lab, b, c, tp, tf = arms[name]
        t0 = time.perf_counter()
        x = b.pay([{"payee": c.account, "amount": 10_000 + k}])
        t1 = time.perf_counter()
        c.pay([], [{"kind": "credit", "cert_obj": x, "out": 0}])
        t2 = time.perf_counter()
        tp.append(t1 - t0)
        tf.append(t2 - t1)
r = {"rounds": N, "seats": SEATS, "delta": base.delta, "clock_skew": base.clock_skew, "w": W,
     "basis": "MEASURED, 2-core lab, medians, interleaved; delta and clock_skew ASSUMED"}
for name in names:
    for i, what in ((3, "pay"), (4, "fold")):
        m = statistics.median(arms[name][i])
        r[f"{name}_{what}_s"] = round(m, 3)
        r[f"{name}_{what}_over_w_delta"] = round(m / statistics.median(arms["w_delta"][i]), 3)
print(json.dumps(r, indent=1))
os.makedirs(os.path.join(R0, "results", "gapB"), exist_ok=True)
json.dump(r, open(os.path.join(R0, "results", "gapB", "echo_w_bench.json"), "w"), indent=1)
