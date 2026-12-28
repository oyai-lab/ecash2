import json, os, statistics, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Lab, Params, seed_preset

N = int(sys.argv[1]) if len(sys.argv) > 1 else 6
SEATS = int(sys.argv[2]) if len(sys.argv) > 2 else 400
arms = {}
for on in (False, True):
    P = Params(**seed_preset("intro126", pass_digests=on))
    lab = Lab(P, seats=SEATS, seed=11, stake=22_000_000)
    b, c = lab.open_account("bob", 50_000_000), lab.open_account("carol", 0)
    b.pay([{"payee": c.account, "amount": 1_000}])
    arms[on] = (lab, b, c, [], [])
for k in range(N):
    for on in ((False, True) if k % 2 == 0 else (True, False)):
        lab, b, c, tp, tf = arms[on]
        t0 = time.perf_counter()
        x = b.pay([{"payee": c.account, "amount": 10_000 + k}])
        t1 = time.perf_counter()
        c.pay([], [{"kind": "credit", "cert_obj": x, "out": 0}])
        t2 = time.perf_counter()
        tp.append(t1 - t0)
        tf.append(t2 - t1)
r = {"rounds": N, "seats": SEATS, "basis": "MEASURED, 2-core lab, medians, interleaved, beside the suite"}
for i, name in ((3, "pay"), (4, "fold")):
    off, on = statistics.median(arms[False][i]), statistics.median(arms[True][i])
    r[name + "_s_off_median"], r[name + "_s_on_median"], r[name + "_on_over_off"] = round(off, 3), round(on, 3), \
        round(on / off, 3)
for on in (False, True):
    ro = arms[on][0].roster
    r["counts_" + ("on" if on else "off")] = {k: getattr(ro, k, 0) for k in
                                              ("passon_hands", "passon_pulls", "passon_digest_bytes",
                                               "echo_digest_bytes", "echo_pulls", "query_digest_answers")}
print(r)
os.makedirs(os.path.join(R0, "results", "gapB"), exist_ok=True)
json.dump(r, open(os.path.join(R0, "results", "gapB", "digests_bench.json"), "w"), indent=1)
