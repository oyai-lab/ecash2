import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import BAND, CURRENCIES, Book, Counter, clear, ref_prices, settle

rng = np.random.default_rng(363)
REF = ref_prices()

def book_random(N, market_share=0.5):
    bk = Book()
    ops = []
    for _ in range(N):
        s, t = (int(x) for x in rng.choice(3, 2, replace=False))
        usd = float(rng.lognormal(6, 1.5))
        amt = max(1, int(usd / REF[s]))
        lim = None if rng.random() < market_share else REF[s] / REF[t] * float(np.exp(rng.normal(0, 0.002)))
        ops.append(bk.commit(f"b{rng.integers(0, max(2, N // 5))}", s, t, amt, lim))
    bk.close()
    for c, o in ops:
        bk.open(c, o)
    return bk

def check(name, ok):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
    return ok

def main():
    oks = []
    bk = book_random(3000)
    b, s, t, a, L = bk.arrays()
    p, e, ex = clear(s, t, a, L, ref=REF)
    r = lambda i, j: p[i] / p[j]
    oks.append(check("rates agree around the loop USD-EUR-BTC", abs(r(0, 1) * r(1, 2) * r(2, 0) - 1) < 1e-12))
    nets, counter = settle(b, s, t, a, p, ex)
    tot = np.array(list(nets.values()), np.int64).sum(axis=0) + np.array(counter, np.int64)
    oks.append(check("bidders plus counter net to exactly zero in every currency (whole minor units)",
                     bool((tot == 0).all())))
    oks.append(check(f"prices stay within the circuit breaker's band (+-{BAND:.0%})",
                     bool(np.all(np.abs(p / REF - 1) <= BAND + 1e-9))))
    oks.append(check("each executed bid's limit is honored",
                     bool((np.isnan(L) | ~ex | (p[s] / p[t] >= L - 1e-15)).all())))
    oks.append(check("dollars stay the numeraire (p[0] unchanged)", p[0] == REF[0]))

    bk2 = Book()
    c, o = bk2.commit("x", 0, 1, 10)
    try:
        bk2.open(c, o)
        oks.append(check("an opening before close is refused", False))
    except ValueError:
        oks.append(check("an opening before close is refused", True))
    bk2.close()
    try:
        bk2.open(c, ("x", 0, 1, 11, None, o[5]))
        oks.append(check("a tampered opening is refused", False))
    except ValueError:
        oks.append(check("a tampered opening is refused", True))
    bk2.open(c, o)
    try:
        bk2.open(c, o)
        oks.append(check("an opening used twice is refused", False))
    except ValueError:
        oks.append(check("an opening used twice is refused", True))
    try:
        Book().commit("x", 0, 0, 5)
        oks.append(check("a bid selling a currency for itself is refused", False))
    except ValueError:
        oks.append(check("a bid selling a currency for itself is refused", True))

    ctr = Counter(allowance_usd=100.0)
    c1 = ctr.convert("alice", 0, 2, 80 * 10**6)
    oks.append(check("a payment within the allowance converts at once at the posted rate",
                     c1.instant and c1.out == int(80 * 10**6 * REF[0] / REF[2])))
    c2 = ctr.convert("bob", 0, 2, 30 * 10**6)
    oks.append(check("a payment above the allowance waits for the auction as a market bid",
                     (not c2.instant) and len(ctr.queued) == 1))
    c3 = ctr.convert("carol", 2, 0, int(60 / REF[2]))
    c4 = ctr.convert("dave", 0, 2, 30 * 10**6)
    oks.append(check("two-way flow releases allowance", c3.instant and c4.instant))
    extra = [Book.commit(ctr.book, "erin", 2, 0, int(25 / REF[2]))]
    p2, nets2, counter2 = ctr.auction(extra)
    tot2 = np.array(list(nets2.values()), np.int64).sum(axis=0) + np.array(counter2, np.int64)
    oks.append(check("the auction settles the queued payment and nets to zero",
                     "bob" in nets2 and nets2["bob"][0] == -30 * 10**6 and nets2["bob"][2] > 0
                     and bool((tot2 == 0).all())))
    oks.append(check("the auction posts its clearing prices and opens a new book",
                     bool((ctr.posted == p2).all()) and not ctr.book.closed and not ctr.queued))

    print("ALL PASS" if all(oks) else "SOME FAILED", f"({sum(oks)} of {len(oks)})")
    return all(oks)

def bench(sizes=(1_000, 10_000, 100_000, 1_000_000)):
    for N in sizes:
        bk = book_random(N)
        b, s, t, a, L = bk.arrays()
        t0 = time.perf_counter()
        p, e, ex = clear(s, t, a, L, ref=REF)
        t1 = time.perf_counter()
        nets, counter = settle(b, s, t, a, p, ex)
        t2 = time.perf_counter()
        cleared = float((a * p[s] * ex).sum())
        resid = float(np.abs(np.array(counter) * p).sum() / 2)
        print(f"N={N:>9,}: clear {t1 - t0:7.3f} s, settle {t2 - t1:7.3f} s for {len(nets):,} bidders, "
              f"executed {ex.mean():.1%}, counter residual {resid / cleared:.3%} of cleared value (MEASURED)")

if __name__ == "__main__":
    ok = main()
    if "--bench" in sys.argv:

        sizes = [int(x.replace("_", "")) for x in sys.argv[sys.argv.index("--bench") + 1:]]
        bench(sizes or (1_000, 10_000, 100_000, 1_000_000))
    sys.exit(0 if ok else 1)
