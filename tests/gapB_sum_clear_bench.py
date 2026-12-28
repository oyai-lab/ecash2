import json, os, random, statistics, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import default_counter

D = 10**6
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "sum_clear_bench.json")

def one(sc, N, seed):
    rng = random.Random(seed)
    bal = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(N)}
    bal["payer"] = [20_000 * D, 0, 0]
    c = default_counter(bal, sum_clear=sc)
    c.quote(0, 1, 600 * D)
    c.convert("payer", 0, 1, 12_000 * D)
    for i in range(N):
        s = rng.randrange(3)
        t = (s + rng.randrange(1, 3)) % 3
        amt = [rng.randrange(1, 5_000) * D, rng.randrange(1, 5_000) * D, rng.randrange(1, 5 * 10**6)][s]
        c.book.commit(f"b{i}", s, t, amt)
    t0 = time.perf_counter()
    p, nets, _ = c.auction()
    return time.perf_counter() - t0, list(p)

def main(reps=6):
    out = {}
    for N in (5, 50, 200):
        a, b, same = [], [], True
        for r in range(reps):
            for sc in ((False, True) if r % 2 == 0 else (True, False)):
                dt, p = one(sc, N, 1000 + r)
                (b if sc else a).append((dt, p))
        for (x, px), (y, py) in zip(a, b):
            same = same and px == py
        m0 = statistics.median(x for x, _ in a)
        m1 = statistics.median(y for y, _ in b)
        out[N] = dict(off_ms=round(m0 * 1e3, 1), on_ms=round(m1 * 1e3, 1), on_over_off=round(m1 / m0, 3),
                      same_prices=same)
        print(N, out[N], flush=True)
    r = {"auction_by_bids": out, "reps_an_arm": reps,
         "basis": "MEASURED, 2-core cloud container, alone; whole default_counter auction, funded and sealed bids"}
    json.dump(r, open(OUT, "w"), indent=1)

if __name__ == "__main__":
    main()
