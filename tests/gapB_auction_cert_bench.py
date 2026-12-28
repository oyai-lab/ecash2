import json, os, statistics, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, default_params
from ecash2.exchange import ref_prices, units
from ecash2.fxlimit import LimitBoard

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "auction_cert_bench.json")

def main(reps=40):
    lab = Lab(default_params(), seats=300, seed=3, stake=200 * 10**6)
    P = lab.P
    boards = {}
    for bind in (False, True):
        b = LimitBoard.from_lab(lab, P.counter_cap_usd, signers=P.n, jury=P.m)
        b.bind = bind
        for lim in b.nodes.values():
            lim.bind = bind
        b.new_round(units(ref_prices()))
        boards[bind] = b
    seats = sorted(boards[False].nodes)
    t = {False: [], True: []}
    for i in range(reps):
        jury = seats[(i * 7) % 150:(i * 7) % 150 + P.m]
        for bind in ((False, True) if i % 2 == 0 else (True, False)):
            t0 = time.perf_counter()
            cid, sigs, ok = boards[bind].sign(jury, 0, 1, 1000)
            t[bind].append(time.perf_counter() - t0)
            assert ok
    m0, m1 = statistics.median(t[False]), statistics.median(t[True])
    t0 = time.perf_counter()
    for _ in range(20):
        boards[True].cert.digest()
    dg = (time.perf_counter() - t0) / 20
    r = {"reps_an_arm": reps, "median_off_ms": round(m0 * 1e3, 3), "median_on_ms": round(m1 * 1e3, 3),
         "on_over_off": round(m1 / m0, 3), "cert_digest_once_a_round_ms": round(dg * 1e3, 3),
         "signers": P.n, "jury": P.m, "seats": 300,
         "basis": "MEASURED, 2-core cloud container, alone; one conversion signed by 86 of a 128 jury"}
    print(r)
    json.dump(r, open(OUT, "w"), indent=1)

if __name__ == "__main__":
    main()
