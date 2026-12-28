import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import miss, leak
from ecash2.core import Lab, Params, Refused, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "stall_leak_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PL(**more):
    kw = dict(miss_reports=True, stall_leak=True, miss_per_seat=False)
    kw.update(more)
    return Params(**seed_preset("c32", **kw))

def slots(lab, k, tag):

    out = []
    for i in range(k):
        a = lab.open_account(f"{tag}{i}", 2_000_000)
        lab.roster.slot_wait(a.head["round"] + 1)
        out.append(a.head)
    return out

def fold(lab, heads):
    items = [(r, h) for h in heads for r in [miss.report(lab, h)] if r is not None]
    return lab.fold_misses(items), len(items)

def t_params():
    P = Params()
    check("params.off_by_default", P.stall_leak is False)
    for bad in (dict(stall_leak=True), dict(stall_leak=True, miss_reports=True, seed_table=True, stall_min=0),
                dict(stall_leak=True, miss_reports=True, seed_table=True, leak_rate=0),
                dict(stall_leak=True, miss_reports=True, seed_table=True, leak_rate=1.5)):
        try:
            Params(**bad)
            check(f"params.refuses {bad}", False, "accepted")
        except ValueError as e:
            check(f"params.refuses {bad}", True, str(e)[:80])

def t_offpath():
    lab = Lab(Params(**seed_preset("c32", miss_reports=True)), seats=160, seed=1)
    try:
        lab.stall_leak_epoch()
        check("offpath.refused_when_off", False, "ran")
    except Refused as e:
        check("offpath.refused_when_off", True, e)

def t_normal_and_minority():
    P = PL()
    lab = Lab(P, seats=160, seed=31)
    heads = slots(lab, 4, "n")
    st0 = dict(lab.roster.stake)
    quiet = random.Random(1).sample([c.seat for c in lab.checkers], 2)
    lab.set_behavior(quiet, "silent")
    n, k = fold(lab, heads)
    e = lab.roster.current()
    burned = lab.stall_leak_epoch(e)
    check("normal.records_count_no_stall_no_loss", not leak.stall_epoch(P, lab.roster, e) and not burned and
          lab.roster.stake == st0, f"{n} of {k} records counted; stalled slots "
                                   f"{len(getattr(lab.roster.miss_book, 'stalls', {}).get(e, {}))}")

    lab2 = Lab(PL(), seats=160, seed=33)
    heads2 = slots(lab2, 4, "m")
    st2 = dict(lab2.roster.stake)
    rot = random.Random(2).sample([c.seat for c in lab2.checkers], 40)
    lab2.set_behavior(rot, "rotten")
    items = []
    for h in heads2:
        t = miss.table(lab2.P, lab2.roster, h)
        victims = [s for s in t if s not in rot][:8]
        r = miss.report(lab2, h, absent=victims)
        if r is not None:
            items.append((r, h))
    n2 = lab2.fold_misses(items)
    e2 = lab2.roster.current()
    b2 = lab2.stall_leak_epoch(e2)
    check("minority.false_records_never_count_no_leak", n2 == 0 and not b2 and lab2.roster.stake == st2,
          f"{len(items)} records filed by the rotten, {n2} counted")

def t_stall_rising_ends():
    P = PL()
    lab = Lab(P, seats=160, seed=35)
    pool = [c.seat for c in lab.checkers]
    silent = random.Random(3).sample(pool, 40)
    stake0 = lab.roster.stake[pool[0]]
    shares = []
    for ep in range(2):
        lab.set_behavior(silent, "honest")
        heads = slots(lab, 5, f"s{ep}_")
        lab.set_behavior(silent, "silent")
        before = dict(lab.roster.stake)
        b0 = lab.roster.burned
        n, k = fold(lab, heads)
        e = lab.roster.current()
        named = set(leak.silent_in_stall(P, lab.roster, e))
        burned = lab.stall_leak_epoch(e)
        again = lab.stall_leak_epoch(e)
        share = {round(burned[s] / before[s], 6) for s in burned}
        shares.append(share)
        check(f"stall.epoch{ep + 1}: stalled, named silent seats leak, answering seats keep their stake",
              leak.stall_epoch(P, lab.roster, e) and named and named <= set(silent) and set(burned) == named and
              all(lab.roster.stake[s] == before[s] for s in pool if s not in named) and
              lab.roster.burned - b0 == sum(burned.values()) and not again,
              f"{n} of {k} records counted, {len(lab.roster.miss_book.stalls[e])} slots stalled, {len(named)} seats "
              f"named, share {share}")
        lab.tick()
    check("rising.one_then_two_percent", shares == [{0.01}, {0.02}], shares)
    lab.set_behavior(silent, "honest")
    heads = slots(lab, 5, "e_")
    st = dict(lab.roster.stake)
    n, k = fold(lab, heads)
    e = lab.roster.current()
    burned = lab.stall_leak_epoch(e)
    check("ends.no_stall_nothing_burned_run_ends", not burned and lab.roster.stake == st and lab.roster.leak_run == 0,
          f"{k} records filed")
    s = silent[0]
    check("stall.burned_not_paid", lab.roster.stake[s] < stake0 and
          all(lab.roster.stake[x] == stake0 for x in pool if x not in silent), lab.roster.stake[s])

def main():
    t_params()
    t_offpath()
    t_normal_and_minority()
    t_stall_rising_ends()
    fails = [r for r in RES if not r["pass"]]
    print(f"\n{len(RES) - len(fails)} of {len(RES)} passed, {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "seconds": round(time.time() - T0, 1),
               "env": {k: os.environ.get(k) for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}}, open(OUT, "w"), indent=1)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
