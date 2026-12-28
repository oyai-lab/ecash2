import json, os, statistics, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params

def run(par, delay, pays=10):
    P = Params(n=75, m=81, v=17, u=15)
    P.fixes["parallel_calls"] = par
    lab = Lab(P, seats=300, memdir=tempfile.mkdtemp(), seed=7)
    a, b = lab.open_account("alice", 50_000_000), lab.open_account("bob", 0)
    if delay:
        for c in lab.checkers:
            for name in ("sign", "accept", "approve", "consume", "abandon"):
                f = getattr(c, name)
                setattr(c, name, (lambda f: lambda *x, **k: (time.sleep(delay), f(*x, **k))[1])(f))
    ts = []
    for _ in range(pays):
        t = time.perf_counter()
        a.pay([{"payee": b.account, "amount": 10_000}])
        ts.append(time.perf_counter() - t)
    return {"median_s": round(statistics.median(ts), 3), "slowest_s": round(max(ts), 3), "payments": pays}

out = {}
for delay in (0.0, 0.02):
    for par in (False, True):
        k = f"{'parallel' if par else 'one by one'}, {int(delay * 1000)} ms per call"
        out[k] = run(par, delay)
        print(k, out[k], flush=True)
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "bench_parallel.json"), "w"), indent=1)
