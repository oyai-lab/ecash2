import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import miss
from ecash2.core import Params, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_perseat_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

class Roster:

    def __init__(self, seat_node: dict):
        self.epochs = [seat_node]

def P_of(per_seat, nodes, **kw):
    return Params(**seed_preset("c64", miss_reports=True, miss_per_seat=per_seat, distinct_nodes=nodes, **kw))

def removed(P, seat_node: dict, counts: dict) -> list:
    b = miss.MissBook()
    b.counts[0] = dict(counts)
    return b.removals(P, Roster(seat_node), 0)

def t_same_one_seat():
    rnd, bad = random.Random(3796), []
    for i in range(2000):
        n = rnd.randint(1, 60)
        nodes = rnd.random() < 0.5
        seats = {f"s{j}": f"k{j}" for j in range(n)}
        keys = list(seats.values()) if nodes else list(seats)
        counts = {k: (rnd.randint(0, 40) if rnd.random() < 0.15 else rnd.randint(0, 3)) for k in keys if rnd.random() < 0.7}
        mm, mf = rnd.randint(1, 6), rnd.choice([1.0, 2.0, 3.5, 4.0, 6.0])
        a = removed(P_of(False, nodes, miss_min=mm, miss_factor=mf), seats, counts)
        b = removed(P_of(True, nodes, miss_min=mm, miss_factor=mf), seats, counts)
        if a != b:
            bad.append((i, a, b))
    check("same_one_seat", not bad, f"2000 random epochs, differing {len(bad)}" + (f"; first {bad[0]}" if bad else ""))

def big_roster(extra: dict) -> dict:

    seats = {f"s{j}": f"k{j}" for j in range(60)}
    for node, w in extra.items():
        for i in range(w):
            seats[f"{node}_{i}"] = node
    return seats

def t_honest_k():
    seats = big_roster({"H": 10})
    counts = {f"k{j}": (1 if j % 3 == 0 else 0) for j in range(60)}
    counts["H"] = 5
    per = removed(P_of(True, True), seats, counts)
    old = removed(P_of(False, True), seats, counts)
    check("honest_k", per == [] and len(old) == 10,
          f"per seat removed {len(per)}; without the switch removed {len(old)} (the 10 seats of H)")

def t_staller_k():
    seats = big_roster({"C": 2})
    counts = {f"k{j}": (1 if j % 4 == 0 else 0) for j in range(60)}
    counts["C"] = 20
    per = removed(P_of(True, True), seats, counts)
    check("staller_k", per == ["C_0", "C_1"], f"removed {per}")

def t_staller_split():
    seats = big_roster({"C": 4})
    counts = {f"k{j}": 0 for j in range(60)}
    counts["C"] = 12
    kept = removed(P_of(True, True), seats, counts)
    counts["C"] = 16
    gone = removed(P_of(True, True), seats, counts)
    check("staller_split", kept == [] and gone == ["C_0", "C_1", "C_2", "C_3"],
          f"12 misses on 4 seats (3 a seat, bar 4): removed {kept}; 16 (4 a seat): removed {gone}")

def t_median_seats():

    seats = {f"s{j}": f"k{j}" for j in range(39)}
    seats["sx"] = "X"
    for i in range(41):
        seats[f"B_{i}"] = "B"
    counts = {f"k{j}": 2 for j in range(39)}
    counts.update({"X": 6, "B": 0})
    per = removed(P_of(True, True), seats, counts)
    check("median_seats", "sx" in per and not any(s.startswith("B_") for s in per),
          f"removed {sorted(per)[:6]}{'...' if len(per) > 6 else ''} ({len(per)} seats)")

def t_exact():

    seats = big_roster({"A": 3, "Z": 3})
    counts = {"A": 12, "Z": 11}
    per = removed(P_of(True, True), seats, counts)
    check("exact", per == ["A_0", "A_1", "A_2"], f"removed {per} (A at 4 a seat, Z at 11/3)")

def t_switch():
    ok = []
    try:
        Params(**seed_preset("c64", miss_reports=False, miss_per_seat=True))
        ok.append(False)
    except ValueError:
        ok.append(True)
    try:
        Params(**seed_preset("c64", miss_reports=True, miss_per_seat=1))
        ok.append(False)
    except ValueError:
        ok.append(True)
    ok.append(Params().miss_per_seat is False)
    check("switch", all(ok), f"{ok}")

def main():
    for t in (t_same_one_seat, t_honest_k, t_staller_k, t_staller_split, t_median_seats, t_exact, t_switch):
        try:
            t()
        except Exception as ex:
            check(t.__name__, False, f"{type(ex).__name__}: {ex}")
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} in {time.time() - T0:.1f} s", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"basis": "MEASURED (lab, one process); rule DERIVED from MissRemovalNodes Opt 2",
                   "voice": "rule", "pass": n, "of": len(RES), "checks": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
