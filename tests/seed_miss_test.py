import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import bls, miss
from ecash2.core import Lab, Params, Refused, Silent, Stall, seed_preset

RES, T0, M = [], time.time(), {}
PER_SEAT = os.environ.get("ECASH2_MISS_PER_SEAT") == "1"
PRESET = os.environ.get("ECASH2_SEED_PRESET", "c64")
OUT = os.environ.get("ECASH2_MISS_OUT") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
    "seed_miss_test_perseat.json" if PER_SEAT else "seed_miss_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(**kw):
    if os.environ.get("ECASH2_SLOW"):
        kw.setdefault("call_timeout", 10.0 * float(os.environ["ECASH2_SLOW"]))
    if PER_SEAT:
        kw.setdefault("miss_per_seat", True)
        kw.setdefault("distinct_nodes", True)
    else:
        kw.setdefault("miss_per_seat", False)
    return Params(**seed_preset(PRESET, miss_reports=True, **kw))

def by_seat(lab, e):

    row = lab.roster.miss_book.counts.get(e, {})
    if not getattr(lab.P, "distinct_nodes", False):
        return row
    return {s: row[k] for s, k in lab.roster.epochs[e].items() if k in row}

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def ready(lab, a):

    lab.roster.slot_wait(a.head["round"] + 1)
    return a.head

def t_none_counts():
    P = P_of()
    lab = Lab(P, seats=200, seed=21)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay(out(b))
    h = ready(lab, a)
    check("none.all_answered", miss.report(lab, h) is None)
    t = miss.table(P, lab.roster, h)
    quiet = [t[0], t[40], t[min(80, len(t) - 1)]]
    for s in quiet:
        lab.net.checkers[s].behavior = "silent"
    c = a.pay(out(b))
    rec = miss.report(lab, c.spent_head())
    ok = rec is not None and rec["absent"] == sorted(quiet) and 2 * len(rec["reporters"]) > len(t)
    n = lab.fold_misses([(rec, c.spent_head()), (rec, c.spent_head())])
    row = by_seat(lab, h["epoch"])
    check("counts.one_record_counted_once", ok and n == 1 and all(row.get(s) == 1 for s in quiet),
          f"absent {len(rec['absent'])}, reporters {len(rec['reporters'])} of {len(t)}, counted {n}")
    M["bytes_3_absent"] = miss.record_bytes(rec)

    honest = next(s for s in t if s not in quiet)
    other = next(s for s in t if s not in quiet and s != honest)
    try:
        miss.sign(lab.net.checkers[honest], c.spent_head(), [other])
        refused = False
    except Refused:
        refused = True
    check("honest_refuse.listed_seat_answers", refused)
    return lab

def t_forged():
    P = P_of()
    lab = Lab(P, seats=200, seed=22, rotten=0.2)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay(out(b))
    h = ready(lab, a)
    t = miss.table(P, lab.roster, h)
    rotten = [s for s in t if lab.net.checkers[s].behavior == "rotten"]
    victim = next(s for s in t if lab.net.checkers[s].behavior == "honest")
    sigs = [miss.sign(lab.net.checkers[s], h, [victim]) for s in rotten]
    rec = {"account": h["account"], "index": h["index"], "round": h["round"], "epoch": h["epoch"], "absent": [victim],
           "reporters": rotten, "sig": bls.aggregate(sigs).hex()}
    why1 = miss.record_ok(P, lab.roster, rec, h)
    honest_more = [s for s in t if s != victim and s not in rotten][:len(t) // 2 + 1 - len(rotten)]
    rec2 = dict(rec, reporters=rotten + honest_more)
    why2 = miss.record_ok(P, lab.roster, rec2, h)
    n = lab.fold_misses([(rec, h), (rec2, h)])
    check("forged.minority_not_most", why1 is not None and "not most" in why1,
          f"{len(rotten)} rotten of {len(t)}: {why1}")
    check("forged.signature_claiming_most", why2 is not None and "signature" in why2 and n == 0, why2)

def t_third():
    P = P_of()

    big = P.m + P.v > 134
    lab = Lab(P, seats=300 if big else 200, seed=23, stake=10 ** 12)
    R = lab.roster
    rnd = random.Random(5)
    accts = [lab.open_account(f"a{i}", 20_000_000) for i in range(30)]
    payee = lab.open_account("p", 0)
    for a in accts:
        a.pay(out(payee))
    silent = set(rnd.sample(sorted(R.epochs[-1]), 100 if big else 66))
    for s in silent:
        lab.net.checkers[s].behavior = "silent"
    stalls, paid, items = 0, 0, []
    t0 = time.time()
    reqs = {}
    for a in accts:
        h = ready(lab, a)
        req = a.build(out(payee), [], epoch=R.current())
        try:
            a.advance(a.collect(req))
            paid += 1
        except (Stall, Refused, Silent):
            stalls += 1
            reqs[a.account] = req
        rec = miss.report(lab, h)
        if rec:
            items.append((rec, h))
            M.setdefault("third_bytes", []).append(miss.record_bytes(rec))
    t_pay = time.time() - t0
    t1 = time.time()
    counted = lab.fold_misses(items)
    t_fold = time.time() - t1
    gone = set(lab.miss_epoch(0))
    check("third.stalls_on_fixed_tables", stalls > 0, f"{stalls} stalled, {paid} paid of {len(accts)} "
          f"({t_pay:.1f} s, MEASURED)")
    check("third.silent_removed_no_honest", gone and gone <= silent and len(gone) >= 0.9 * len(silent),
          f"removed {len(gone)} of {len(silent)} silent; honest removed {len(gone - silent)}; records {counted} "
          f"summed in {t_fold:.2f} s at the fold (MEASURED)")
    M["third"] = {"accounts": len(accts), "stalled": stalls, "paid": paid, "records": counted,
                  "removed": len(gone), "silent": len(silent), "honest_removed": len(gone - silent),
                  "fold_seconds": round(t_fold, 3), "fold_ms_per_record": round(1000 * t_fold / max(counted, 1), 2)}

    n1, n2 = lab.open_account("n1", 20_000_000), lab.open_account("n2", 0)
    n1.pay(out(n2))
    c = n1.pay(out(n2))
    stuck = next((a for a in accts if a.account in reqs), None)
    waits = None
    if stuck is not None:
        try:
            stuck.collect(reqs[stuck.account])
            waits = False
        except (Stall, Refused, Silent) as e:
            waits = "skipped" in str(getattr(e, "why", e)) or isinstance(e, Stall)
    check("third.new_epoch_pays", c.spent_head()["epoch"] == R.current(), f"epoch {R.current()}")
    check("third.old_slot_waits_same_table", waits is not False,
          "a slot drawn before the removal waits on its own table (OPEN: liveness for the proof)")

def t_minority():
    P = P_of()
    lab = Lab(P, seats=200, seed=24, rotten=0.2)
    accts = [lab.open_account(f"a{i}", 20_000_000) for i in range(12)]
    payee = lab.open_account("p", 0)
    items, refused = [], 0
    for a in accts:
        a.pay(out(payee))
        h = ready(lab, a)
        t = miss.table(P, lab.roster, h)
        rotten = [s for s in t if lab.net.checkers[s].behavior == "rotten"]
        victims = sorted(s for s in t if lab.net.checkers[s].behavior == "honest")[:3]
        sigs = [miss.sign(lab.net.checkers[s], h, victims) for s in rotten]
        items.append(({"account": h["account"], "index": h["index"], "round": h["round"], "epoch": h["epoch"],
                       "absent": victims, "reporters": rotten, "sig": bls.aggregate(sigs).hex()}, h))
    counted = lab.fold_misses(items)
    gone = lab.miss_epoch(0)
    honest_gone = [s for s in gone if lab.net.checkers[s].behavior == "honest"]
    check("minority.no_honest_removed", counted == 0 and not honest_gone,
          f"{len(items)} forged records, {counted} counted, honest removed {len(honest_gone)}")

def t_union():
    P = P_of()
    lab = Lab(P, seats=200, seed=25)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay(out(b))
    h = ready(lab, a)
    t = miss.table(P, lab.roster, h)
    quiet = sorted([t[1], t[45], t[min(90, len(t) - 2)]])
    for s in quiet:
        lab.net.checkers[s].behavior = "silent"
    c = a.pay(out(b))
    hs = c.spent_head()
    short = miss.report(lab, hs, absent=[quiet[0]])
    full = miss.report(lab, hs)
    ok_short = short is not None and miss.record_ok(P, lab.roster, short, hs) is None
    n1 = lab.fold_misses([(short, hs)])
    n2 = lab.fold_misses([(full, hs)])
    n3 = lab.fold_misses([(full, hs), (short, hs)])
    row = by_seat(lab, hs["epoch"])
    check("union.short_list_cannot_shield", ok_short and n1 == 1 and n2 == 1 and all(row.get(s) == 1 for s in quiet),
          f"short {short and short['absent']}, full {full and full['absent']}, counted {n1}+{n2}, "
          f"misses {[row.get(s) for s in quiet]}")
    check("union.each_seat_once_a_slot", n3 == 0 and all(row.get(s) == 1 for s in quiet),
          f"replays counted {n3}")

def main():
    for t in (t_none_counts, t_forged, t_third, t_minority, t_union):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    if M.get("third_bytes"):
        lab_b = [x["lab"] for x in M["third_bytes"]]
        pk_b = [x["packed"] for x in M["third_bytes"]]
        M["third_bytes"] = {"records": len(lab_b), "lab_median": statistics.median(lab_b), "lab_max": max(lab_b),
                            "packed_median": statistics.median(pk_b), "packed_max": max(pk_b)}
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
    print(json.dumps(M))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "measured": M, "results": RES},
                  f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
