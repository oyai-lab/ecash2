import json, os, random, statistics, sys, time, types
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import core
from ecash2.core import Roster, node_key

OUT = []
core.head_seed = lambda P, head, roster=None: head["seed"]
core.lot_bound = lambda P, roster, head: None

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def reference(P, roster, seed, e):

    ranked = roster.draw("signers", seed, e, len(roster.epochs[e]))
    reg = roster.bls[e] if e < len(roster.bls) else {}
    nodes, blss, out = set(), set(), []
    for s in ranked:
        k, b = node_key(roster, e, s), reg.get(s)
        if k is None or k.lower() in nodes or (b is not None and b in blss):
            continue
        nodes.add(k.lower())
        if b is not None:
            blss.add(b)
        out.append(s)
        if len(out) >= P.m + P.v:
            break
    return out

def make(n, keys, bls_keys=None, nokey=0.0, rng=None):
    R = Roster()
    ep, bl = {}, {}
    for i in range(n):
        s = f"seat{i:07d}"
        ep[s] = None if rng.random() < nokey else f"{rng.randrange(keys):064X}"
        if bls_keys:
            bl[s] = f"bls{rng.randrange(bls_keys)}"
    R.epochs.append(ep)
    R.bls = [bl] if bls_keys else []
    return R

rng = random.Random(3791)
cases = [("no key repeats", 3000, 10**12, None, 0.0),
         ("keys repeat a little", 3000, 2500, None, 0.0),
         ("a few keys, many seats", 3000, 400, None, 0.0),
         ("BLS keys repeat", 3000, 10**12, 900, 0.0),
         ("a tenth of seats with no key", 3000, 10**12, None, 0.1),
         ("fewer distinct keys than m + v", 3000, 90, None, 0.0),
         ("pool smaller than m + v", 120, 10**12, None, 0.0)]
for m, v in ((35, 128), (35, 64), (35, 32)):
    P = types.SimpleNamespace(m=m, v=v)
    for name, n, keys, bk, nk in cases:
        for counter in (False, True):
            bad = 0
            for t in range(20):
                R = make(n, keys, bk, nk, rng)
                R.counter_draw = counter
                seed = rng.randbytes(32)
                want = reference(P, R, seed, 0)
                R2 = make(0, 1, None, 0.0, rng)
                R2.epochs, R2.bls, R2.counter_draw = R.epochs, R.bls, counter
                got = core.seed_distinct(P, R2, {"seed": seed}, 0)
                bad += got != want
            check(f"same: {m}+{v}, {name}, counter_draw {'on' if counter else 'off'}", bad == 0, f"{bad} of 20 tables differ")

timing = []
P = types.SimpleNamespace(m=35, v=128)
for n in (32_955, 302_620):
    R = make(n, 10**12, None, 0.0, rng)
    R.counter_draw = True
    R.draw("signers", b"warm", 0, 1)
    old, new = [], []
    for k in range(5):
        seed = rng.randbytes(32)
        t0 = time.perf_counter(); a = reference(P, R, seed, 0); old.append(time.perf_counter() - t0)
        t0 = time.perf_counter(); b = core.seed_distinct(P, R, {"seed": seed}, 0); new.append(time.perf_counter() - t0)
        assert a == b
    row = {"seats": n, "whole_pool_walk_ms": round(statistics.median(old) * 1e3, 2),
           "lazy_walk_ms": round(statistics.median(new) * 1e3, 3)}
    timing.append(row)
    print(f"  {n:>8,} seats, counter_draw on, one cold table of 163: whole-pool walk {row['whole_pool_walk_ms']:>9.2f} ms,"
          f" this walk {row['lazy_walk_ms']:>7.3f} ms (median of 5)")
check("cost: this walk does not grow with the pool (hundredfold within 3x of tenfold)",
      timing[1]["lazy_walk_ms"] < 3 * timing[0]["lazy_walk_ms"] + 0.5, timing)

ok = all(o["pass"] for o in OUT)
print(f"{sum(o['pass'] for o in OUT)} of {len(OUT)} PASS")
os.makedirs(os.path.join(R0, "results", "seed"), exist_ok=True)
json.dump({"checks": OUT, "timing_MEASURED": timing, "python": sys.version.split()[0]},
          open(os.path.join(R0, "results", "seed", "seed_distinct_lazy_test.json"), "w"), indent=1)
sys.exit(0 if ok else 1)
