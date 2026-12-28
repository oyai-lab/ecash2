import json, os, sys, time, statistics
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Roster

OUT = []

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def roster(n):
    R = Roster()
    R.epochs.append({f"seat{i:07d}": "00" for i in range(n)})
    return R

R = roster(3000)
R.counter_draw = True
h = os.urandom(32)
a = R.draw("signers", h, 0, 128)
check("128 places, no seat twice", len(a) == 128 and len(set(a)) == 128, len(set(a)))
check("same head, same jury", a == R.draw("signers", h, 0, 128))
check("another head, another jury", a != R.draw("signers", os.urandom(32), 0, 128))
check("asking for more only extends the list", R.draw("signers", h, 0, 200)[:128] == a)
ex = set(a[:10])
b = R.draw("signers", h, 0, 128, exclude=ex)
check("excluded seats passed over, counter goes on", not (ex & set(b)) and b[:118] == a[10:] and len(b) == 128)
check("whole pool asked: a permutation", sorted(R.draw("signers", h, 0, 3000)) == sorted(R.epochs[0]))
Rs = roster(300)
Rs.counter_draw = True
hits = {}
T = 4000
for t in range(T):
    for s in Rs.draw("signers", t.to_bytes(4, "big"), 0, 30):
        hits[s] = hits.get(s, 0) + 1
exp = T * 30 / 300
chi = sum((hits.get(s, 0) - exp) ** 2 / exp for s in Rs.epochs[0])
check("near uniform over seats (chi-square, 299 d.f.)", chi < 400, f"chi2 {chi:.1f}, expected about 299")

timing = []
for n in (1_000, 10_000, 100_000, 1_000_000):
    Rr = roster(n)
    rank, ctr = [], []
    reps = 3 if n >= 100_000 else 10
    for k in range(reps):
        hd = os.urandom(32)
        t0 = time.perf_counter(); Rr.draw("signers", hd, 0, 128); rank.append(time.perf_counter() - t0)
    Rr.counter_draw = True
    Rr.draw("signers", b"warm", 0, 128)
    for k in range(50):
        hd = os.urandom(32)
        t0 = time.perf_counter(); Rr.draw("signers", hd, 0, 128); ctr.append(time.perf_counter() - t0)
    row = {"pool": n, "ranked_ms": round(statistics.median(rank) * 1e3, 3),
           "counter_ms": round(statistics.median(ctr) * 1e3, 3)}
    timing.append(row)
    print(f"  pool {n:>9,}: ranked draw {row['ranked_ms']:>10.3f} ms   counter draw {row['counter_ms']:>7.3f} ms  (median, jury 128)")
c = [r["counter_ms"] for r in timing]
check("counter draw does not grow with the pool (1M pool within 3x of 1k)", c[-1] < 3 * c[0] + 0.5, c)

ok = all(o["pass"] for o in OUT)
print(f"{sum(o['pass'] for o in OUT)} of {len(OUT)} PASS")
os.makedirs(os.path.join(R0, "results"), exist_ok=True)
json.dump({"checks": OUT, "timing_MEASURED": timing, "python": sys.version.split()[0]},
          open(os.path.join(R0, "results", "counter_draw_test.json"), "w"), indent=1)
sys.exit(0 if ok else 1)
