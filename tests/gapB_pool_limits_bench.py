import json, os, statistics, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import ref_prices, units
from ecash2.fxlimit import LimitBoard

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "pool_limits_bench.json")

def main(reps=40, rounds=12):
    q = units(ref_prices())
    boards = {}
    for on in (False, True):
        P = default_params() if on else Params(**seed_preset("intro126", auction_pool_limits=False))
        lab = Lab(P, seats=300, seed=3, stake=200 * 10**6)
        b = LimitBoard.from_lab(lab, P.counter_cap_usd, signers=P.n, jury=P.m)
        b.new_round(q)
        boards[on] = b
    P = default_params()
    seats = sorted(boards[False].nodes)
    t = {False: [], True: []}
    for i in range(reps):
        jury = seats[(i * 7) % 150:(i * 7) % 150 + P.m]
        for on in ((False, True) if i % 2 == 0 else (True, False)):
            t0 = time.perf_counter()
            cid, sigs, ok = boards[on].sign(jury, 0, 1, 1000)
            t[on].append(time.perf_counter() - t0)
            assert ok
    r_ = {False: [], True: []}
    for i in range(rounds):
        for on in ((False, True) if i % 2 == 0 else (True, False)):
            t0 = time.perf_counter()
            boards[on].new_round(q)
            r_[on].append(time.perf_counter() - t0)
    m0, m1 = statistics.median(t[False]), statistics.median(t[True])
    n0, n1 = statistics.median(r_[False]), statistics.median(r_[True])

    def size(c):
        return sum(len(str(k).encode()) + 8 * len(v) for k, v in c.limits.items())
    r = {"reps_an_arm": reps, "rounds_an_arm": rounds,
         "conversion_median_off_ms": round(m0 * 1e3, 3), "conversion_median_on_ms": round(m1 * 1e3, 3),
         "conversion_on_over_off": round(m1 / m0, 3),
         "round_median_off_ms": round(n0 * 1e3, 2), "round_median_on_ms": round(n1 * 1e3, 2),
         "round_on_over_off": round(n1 / n0, 3),
         "cert_rows_off": len(boards[False].cert.limits), "cert_rows_on": len(boards[True].cert.limits),
         "cert_row_bytes_off": size(boards[False].cert), "cert_row_bytes_on": size(boards[True].cert),
         "signers": P.n, "jury": P.m, "seats": 300,
         "basis": "MEASURED, 2-core cloud container, alone; arms interleaved; row bytes DERIVED (name plus 8 bytes a "
                  "currency)"}
    print(r)
    json.dump(r, open(OUT, "w"), indent=1)

if __name__ == "__main__":
    main()
