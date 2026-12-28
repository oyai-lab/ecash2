import json, os, random, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import miss
from ecash2.core import Params, seed_preset

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_perseat_shield_test.json")

class StubRoster:
    def __init__(self, seat_node):
        self.epochs = [dict(seat_node)]

def main():
    t0 = time.time()
    seat_node, held = {}, {}
    for pre, n, w in (("c", 40, 1), ("h", 20, 8)):
        for i in range(n):
            for j in range(w):
                seat_node[f"{pre}{i}.{j}"] = f"{pre}{i}"
                held.setdefault(f"{pre}{i}", []).append(f"{pre}{i}.{j}")
    R = StubRoster(seat_node)
    corrupt = {s for s in seat_node if s.startswith("c")}
    off = Params(**seed_preset("c64", distinct_nodes=True, miss_per_seat=False))
    on = Params(**seed_preset("c64", distinct_nodes=True, miss_per_seat=True))
    rnd = random.Random(3)
    shield_off = caught_on = honest_on = 0
    for _ in range(200):
        bad = rnd.randint(6, 20)
        counts = {k: (bad if k.startswith("c") else sum(rnd.choice((0, 0, 1)) for _ in held[k])) for k in held}
        res = {}
        for name, P in (("off", off), ("on", on)):
            b = miss.MissBook()
            b.counts[0] = counts
            res[name] = set(b.removals(P, R, 0))
        shield_off += not (res["off"] & corrupt)
        caught_on += res["on"] >= corrupt
        honest_on += len(res["on"] - corrupt)
    ok = shield_off == 200 and caught_on == 200 and honest_on == 0
    out = {"pass": ok, "draws": 200, "shielded_switch_off": shield_off, "all_caught_switch_on": caught_on,
           "honest_seats_removed_switch_on": honest_on, "seconds": round(time.time() - t0, 2),
           "basis": "MEASURED (lab model, stub roster); seat and node counts ASSUMED"}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, "w"), indent=1)
    print(("PASS " if ok else "FAIL ") + json.dumps(out))
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
