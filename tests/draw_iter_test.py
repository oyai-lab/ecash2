import json, os, sys, time, types
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import core
from ecash2.core import Roster, Refused

OUT = []

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def roster(n, ops=0, ctr=False):
    R = Roster()
    R.epochs.append({f"seat{i:07d}": "00" for i in range(n)})
    for i in range(n):
        if ops:
            R.operator[f"seat{i:07d}"] = f"op{i % ops:02d}"
    R.counter_draw = ctr
    return R

core.head_seed = lambda P, head, roster=None: head["seed"]
core.lot_bound = lambda P, roster, head: None
P = types.SimpleNamespace(balanced_ops=4, m=52, v=16)

def old_balanced(R, seed, e=0):
    ops, k, j = P.balanced_ops, P.m // P.balanced_ops, P.v // P.balanced_ops
    got, sig, ver = {}, [], []
    for s in R.draw("signers", seed, e, len(R.epochs[e])):
        o = R.operator.get(s)
        if o is None:
            continue
        c = got.get(o, 0)
        if c < k:
            sig.append(s)
        elif c < k + j:
            ver.append(s)
        else:
            continue
        got[o] = c + 1
    if len(got) != ops or any(c < k + j for c in got.values()):
        raise Refused("x")
    return sig, ver

for ctr in (False, True):
    R = roster(2000, ctr=ctr)
    h = os.urandom(32)
    check(f"draw_iter == draw(whole pool), counter_draw={ctr}",
          list(R.draw_iter("signers", h, 0)) == R.draw("signers", h, 0, 2000))
    agree = True
    for t in range(20):
        R = roster(1500, ops=4, ctr=ctr)
        seed = os.urandom(32)
        agree &= core.balanced_places(P, R, {"seed": seed}, 0) == old_balanced(R, seed)
    check(f"balanced_places same lists as the full walk, 20 heads, counter_draw={ctr}", agree)
    R = roster(1500, ops=5, ctr=ctr)
    try:
        core.balanced_places(P, R, {"seed": b"x"}, 0); refused = False
    except Refused:
        refused = True
    check(f"balanced_places still refuses with an operator over the count, counter_draw={ctr}", refused)

    R = roster(1500, ctr=ctr)
    keys = {f"seat{i:07d}": f"node{i - (i % 3 == 2):07d}" for i in range(1500)}
    core.node_key = lambda roster, e, s: keys[s]
    agree = True
    for t in range(20):
        seed = os.urandom(32)
        R._ranked.clear()
        got = core.seed_distinct(P, R, {"seed": seed}, 0)
        nodes, ref = set(), []
        for s in R.draw("signers", seed, 0, 1500):
            if keys[s].lower() in nodes:
                continue
            nodes.add(keys[s].lower()); ref.append(s)
            if len(ref) >= P.m + P.v:
                break
        agree &= got == ref
    check(f"seed_distinct same table as the full walk, 20 heads, counter_draw={ctr}", agree)

times = {}
for ctr in (False, True):
    ts = []
    for t in range(3):
        R = roster(100_000, ops=4, ctr=ctr)
        R.draw("signers", b"warm", 0, 1)
        t0 = time.perf_counter(); core.balanced_places(P, R, {"seed": os.urandom(32)}, 0); ts.append(time.perf_counter() - t0)
    times["counter" if ctr else "ranked"] = round(sorted(ts)[1] * 1000, 2)
check("balanced_places cold at 100,000 seats, 4 operators, 52+16 places (ms, median of 3, MEASURED)",
      times["counter"] < times["ranked"], times)

n = sum(o["pass"] for o in OUT)
print(f"{n} of {len(OUT)} PASS")
os.makedirs(os.path.join(R0, "results"), exist_ok=True)
json.dump({"checks": OUT, "times_ms": times, "basis": "MEASURED, cloud container, Python"},
          open(os.path.join(R0, "results", "draw_iter_test.json"), "w"), indent=1)
sys.exit(0 if n == len(OUT) else 1)
