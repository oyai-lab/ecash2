import sys, time, statistics
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, default_params
from ecash2.desk import Desk
def run(lim, k):
    P = default_params(counter_limits=lim)
    lab = Lab(P, seats=400, seed=61)
    a = lab.open_account("alice", 5_000_000); e = lab.open_account("emile", 0, cur="EUR")
    d = Desk(lab); ts = []
    for _ in range(k):
        d._ready(a); t = time.perf_counter(); _, lo, g = d.pay_across(a, "USD", e.account, "EUR", 300_000)
        ts.append((time.perf_counter()-t)*1000); assert lo is not None
    return ts
r = {True: [], False: []}
t0=time.time()
for _ in range(int(sys.argv[1])):
    for lim in (False, True): r[lim] += run(lim, int(sys.argv[2]))
for lim in (False, True):
    s = sorted(r[lim]); print(lim, "median %.1f ms p90 %.1f ms n=%d" % (statistics.median(s), s[int(.9*len(s))], len(s)))
print("ratio %.3f  (%.0f s)" % (statistics.median(r[True]) / statistics.median(r[False]), time.time()-t0))
