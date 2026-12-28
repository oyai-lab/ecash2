import json, os, random, statistics, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import miss
from ecash2.core import Params, seed_preset

class R:
    def __init__(self, m): self.epochs = [m]

rnd = random.Random(3796)
seats, j = {}, 0
for n in range(1000):
    for _ in range(rnd.randint(1, 5)):
        if j < 3000:
            seats[f"s{j}"] = f"k{n}"; j += 1
b = miss.MissBook()
b.counts[0] = {k: rnd.choice([0, 0, 0, 1, 2]) for k in set(seats.values())}
out = {}
for name, ps in (("off", False), ("per_seat", True)):
    P = Params(**seed_preset("c64", miss_reports=True, distinct_nodes=True, miss_per_seat=ps))
    t = []
    for _ in range(30):
        s = time.perf_counter(); b.removals(P, R(seats), 0); t.append(time.perf_counter() - s)
    out[name] = {"median_ms": round(1000 * statistics.median(t), 2), "max_ms": round(1000 * max(t), 2)}
out.update(seats=len(seats), nodes=len(set(seats.values())), basis="MEASURED, one process, 2-core container")
print(json.dumps(out))
