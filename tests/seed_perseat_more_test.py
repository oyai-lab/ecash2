import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import miss
from ecash2.core import Lab, Params, Refused, Silent, Stall, seed_preset, SEED_PRESETS

RES, M, T0 = [], {}, time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "perseat",
                   "seed_perseat_more_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

class FakeRoster:

    def __init__(self, seat_keys: dict):
        self.epochs = [dict(seat_keys)]

def P_of(per_seat, distinct=True, preset="c64", **kw):
    return Params(**seed_preset(preset, miss_reports=True, distinct_nodes=distinct, miss_per_seat=per_seat, **kw))

def removed(P, seat_keys, counts):

    book = miss.MissBook()
    book.counts[0] = dict(counts)
    return set(book.removals(P, FakeRoster(seat_keys), 0))

def nodes(spec):

    out = {}
    for name, k in spec:
        for j in range(k):
            out[f"{name}.{j}"] = name
    return out

def t_params():
    ok = []
    for bad in (dict(miss_per_seat=1), dict(miss_per_seat=True, miss_reports=False)):
        try:
            Params(**seed_preset("c64", **bad))
            ok.append(False)
        except ValueError:
            ok.append(True)

    ok.append(all(Params(**seed_preset(n)).miss_per_seat == bool(Params(**seed_preset(n)).miss_reports)
                  for n in SEED_PRESETS))
    ok.append(all(Params(**seed_preset(n, miss_reports=True)).miss_per_seat for n in SEED_PRESETS))
    ok.append(not Params(**seed_preset("c64", miss_per_seat=False)).miss_per_seat)
    ok.append(not Params(**seed_preset("c64", miss_reports=False)).miss_per_seat)
    ok.append(Params().miss_per_seat is False)
    check("params.switch_checked_preset_default", all(ok), f"{ok}")

def t_off_same():
    rnd = random.Random(7)
    diff = 0
    for trial in range(400):
        n = rnd.randint(5, 300)
        seat_keys = {f"s{i}": f"k{i}" for i in range(n)}
        counts = {f"s{i}": (rnd.randint(0, 3) if rnd.random() < 0.9 else rnd.randint(0, 60)) for i in range(n)}
        a = removed(P_of(False, distinct=False), seat_keys, counts)
        b = removed(P_of(True, distinct=False), seat_keys, counts)
        diff += a != b
    check("off_same.distinct_off_unchanged", diff == 0, f"{diff} of 400 random epochs differ")

def t_kseat():

    rows = {}
    for k in (2, 10, 50):
        spec = [("big", k)] + [(f"n{i}", 1) for i in range(3000 - k)]
        counts = {"big": k, **{f"n{i}": 1 for i in range(3000 - k)}}
        built = "big.0" in removed(P_of(False), nodes(spec), counts)
        per = "big.0" in removed(P_of(True), nodes(spec), counts)
        rows[k] = (built, per)

    check("kseat.per_seat_keeps_honest_k_seat_node", not any(p for _, p in rows.values()),
          f"lost every seat (as built, per seat): {rows}")
    check("kseat.as_built_penalty_shown", rows[10][0] and rows[50][0] and not rows[2][0],
          "control: as built a 10- and a 50-seat honest node lose every seat at one miss a seat")
    M["kseat"] = {str(k): {"as_built_removed": a, "per_seat_removed": b} for k, (a, b) in rows.items()}

def t_shield():
    H, x = 20, 10
    spec = [(f"h{i}", 2) for i in range(H)] + [(f"c{i}", 1) for i in range(H)]
    counts = {**{f"h{i}": 0 for i in range(H)}, **{f"c{i}": x for i in range(H)}}
    sk = nodes(spec)
    corrupt = {s for s, k in sk.items() if k.startswith("c")}
    built = removed(P_of(False), sk, counts)
    per = removed(P_of(True), sk, counts)
    check("shield.as_built_shields", not built,
          f"control: median over node keys ({H} honest, {H} corrupt keys) lifts the bar to 4 * ({x} / 2 + 1) = "
          f"{4 * (x / 2 + 1):g} > {x}; removed {len(built)}")
    check("shield.per_seat_catches_no_honest", per == corrupt,
          f"median over seats is 0 (two thirds of the seats honest); removed {len(per)} of {len(corrupt)} stallers, "
          f"honest removed {len(per - corrupt)}")

def t_split():

    base = [(f"h{i}", 1) for i in range(94)]
    hc = {f"h{i}": (i % 3 == 0) * 1 for i in range(94)}
    one = removed(P_of(True), nodes(base + [("s", 6)]), {**hc, "s": 6 * 12})
    six = removed(P_of(True), nodes(base + [(f"s{j}", 1) for j in range(6)]), {**hc, **{f"s{j}": 12 for j in range(6)}})
    honest_gone = {s for s in one | six if s.startswith("h")}
    check("split.same_either_way", len(one) == 6 and len(six) == 6 and not honest_gone,
          f"one 6-seat node: {len(one)} seats removed; six one-seat nodes: {len(six)}; honest {len(honest_gone)}")

def t_minority():
    rnd = random.Random(11)
    spec = [(f"n{i}", rnd.choice((1, 1, 1, 2, 3))) for i in range(150)] + [("bad", 2)]
    sk = nodes(spec)
    held = {}
    for s, k in sk.items():
        held[k] = held.get(k, 0) + 1
    counts = {k: sum(rnd.random() < 0.3 for _ in range(4 * w)) for k, w in held.items() if k != "bad"}
    counts["bad"] = 2 * 20
    gone = removed(P_of(True), sk, counts)
    check("minority.only_the_far_node", gone == {"bad.0", "bad.1"},
          f"removed {sorted(gone)[:6]}; honest removed {len([s for s in gone if not s.startswith('bad')])}")

def t_lab():
    P = P_of(True, preset="c32")
    lab = Lab(P, seats=200, seed=31, stake=10 ** 12)
    R = lab.roster
    seats = sorted(R.epochs[-1])
    w, copiers = seats[0], seats[1:3]
    keys = dict(R.epochs[-1])
    bl = {c.seat: (c.bpk, c.bpop) for c in lab.checkers}
    for s in copiers:
        keys[s], bl[s] = keys[w], bl[w]
    R.new_epoch(keys, bl, True, True, False, False)
    e = R.current()
    big = {s for s in R.epochs[e] if R.epochs[e][s] == keys[w]}
    rnd = random.Random(3)
    others = set(rnd.sample(sorted(set(R.epochs[e]) - big), 20))
    silent = big | others
    accts = [lab.open_account(f"a{i}", 20_000_000) for i in range(30)]
    payee = lab.open_account("p", 0)
    for a in accts:
        a.pay([{"payee": payee.account, "amount": 1_000_000}])
    for s in silent:
        lab.net.checkers[s].behavior = "silent"
    items, stalls = [], 0
    t0 = time.time()
    for a in accts:
        R.slot_wait(a.head["round"] + 1)
        h = a.head
        req = a.build([{"payee": payee.account, "amount": 1_000_000}], [], epoch=R.current())
        try:
            a.advance(a.collect(req))
        except (Stall, Refused, Silent):
            stalls += 1
        rec = miss.report(lab, h)
        if rec:
            items.append((rec, h))
    t_pay = time.time() - t0
    t1 = time.time()
    counted = lab.fold_misses(items)
    t_fold = time.time() - t1
    book = R.__dict__["miss_book"]
    row = book.counts.get(e, {})
    gone = set(lab.miss_epoch(e))
    check("lab.silent_nodes_removed_no_honest", gone == silent,
          f"removed {len(gone)} of {len(silent)} silent seats (the 3-seat node: {len(big & gone)} of 3, misses "
          f"{row.get(keys[w], 0)}, {row.get(keys[w], 0) / 3:.2f} a seat); honest removed {len(gone - silent)}; "
          f"{counted} records; {stalls} of 30 stalled; pay {t_pay:.1f} s, fold {t_fold:.2f} s (MEASURED)")
    M["lab"] = {"silent_seats": len(silent), "removed": len(gone), "honest_removed": len(gone - silent),
                "records": counted, "stalled": stalls, "big_node_misses": row.get(keys[w], 0),
                "pay_seconds": round(t_pay, 2), "fold_seconds": round(t_fold, 3)}

def main():
    for t in (t_params, t_off_same, t_kseat, t_shield, t_split, t_minority, t_lab):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "measured": M, "results": RES},
                  f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
