import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, cert_copy, fold_copy, ser

P = Params(n=75, m=81, v=17, u=15, hidden_amounts=True, profile="coin", call_timeout=60.0)
lab = Lab(P, seats=300, seed=5, stake=22_000_000)
a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
c = a.pay([{"payee": b.account, "amount": 1_000_000}])
f = b.pay([], [lab.credit(c, 0)]).folds[0]

def ms(fn, n=100):
    t = []
    for _ in range(n):
        s = time.perf_counter()
        fn()
        t.append((time.perf_counter() - s) * 1000)
    return round(statistics.median(t), 3)

print(f"certificate {len(ser(c))} bytes; median of 100, MEASURED in this container (other load on it)")
print(f"copy of a certificate {ms(lambda: cert_copy(P, c))} ms; of a fold with its quorums {ms(lambda: fold_copy(P, f))} ms")
