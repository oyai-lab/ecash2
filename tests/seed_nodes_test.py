import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, Stall, node_count, seed_preset, signer_places,
                         verifier_places, acceptance_ok, check_epoch)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_nodes_test.json")
SEATS = 200

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def table(P, roster, head):
    return list(signer_places(P, roster, head)) + list(verifier_places(P, roster, head))

def slots(roster, head, k):

    roster.slot_wait(head["round"] + 1)
    return [dict(head, index=head["index"] + j) for j in range(k)]

def t_same():
    for name in ("c128", "c64", "c32"):
        Pon, Poff = Params(**seed_preset(name, distinct_nodes=True)), Params(**seed_preset(name))
        lab = Lab(Pon, seats=SEATS, seed=11)
        a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
        a.pay(out(b))
        diff = sum(table(Pon, lab.roster, h) != table(Poff, lab.roster, h) for h in slots(lab.roster, a.head, 60))
        check(f"same.{name}", diff == 0, f"{diff} of 60 slots differ")

def t_pays():
    for name in ("c128", "c64", "c32"):
        P = Params(**seed_preset(name, distinct_nodes=True))
        lab = Lab(P, seats=SEATS, seed=7)
        a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
        t = time.time()
        a.pay(out(b))
        a.pay(out(b))
        check(f"pays.{name}", a.head["index"] == 3 and getattr(a, "accept_error", None) is None,
              f"two payments {time.time() - t:.2f} s (MEASURED)")

def shared_lab(P, seed=5, copies=8):

    lab = Lab(P, seats=SEATS, seed=seed)
    seats = sorted(lab.roster.epochs[-1])
    w, copiers = seats[0], seats[1:1 + copies]
    keys = dict(lab.roster.epochs[-1])
    bls = {c.seat: (c.bpk, c.bpop) for c in lab.checkers}
    for x in copiers:
        keys[x], bls[x] = keys[w], bls[w]
    lab.roster.new_epoch(keys, bls, True, True, False, False)
    e = lab.roster.current()
    held = [s for s in lab.roster.epochs[e] if lab.roster.epochs[e][s] == keys[w]]
    if len(held) != copies + 1:
        raise RuntimeError(f"lab setup: {len(held)} seats hold the copied key, not {copies + 1}")
    return lab, keys[w], set(held)

def t_shared():
    for name in ("c64", "c32"):
        Pon, Poff = Params(**seed_preset(name, distinct_nodes=True)), Params(**seed_preset(name))
        lab, k, held = shared_lab(Pon)
        a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
        a.pay(out(b))
        worst_on = worst_off = 0
        full = True
        for h in slots(lab.roster, a.head, 100):
            ton, toff = table(Pon, lab.roster, h), table(Poff, lab.roster, h)
            e = check_epoch(Pon, lab.roster, h)
            worst_on = max(worst_on, len(held & set(ton)))
            worst_off = max(worst_off, len(held & set(toff)))
            full = full and len(ton) == Pon.m + Pon.v and node_count(lab.roster, e, ton) == len(ton)
        check(f"shared.{name}.one_seat_a_table_on", worst_on <= 1 and full,
              f"most seats of the copied key at one table: {worst_on}; every table {Pon.m + Pon.v} distinct keys: {full}")
        check(f"shared.{name}.many_with_switch_off", worst_off >= 2,
              f"most seats of the copied key at one table with distinct_nodes off: {worst_off}")
        t = time.time()
        why = None
        try:
            a.pay(out(b))
        except (Refused, Silent, Stall) as x:
            why = getattr(x, "why", str(x)) or type(x).__name__
        check(f"shared.{name}.pays_on", why is None and getattr(a, "accept_error", None) is None,
              f"{why or 'paid'} ({time.time() - t:.2f} s, MEASURED)")

def t_fixed():
    P = Params(**seed_preset("c64", distinct_nodes=True))
    lab, _, _ = shared_lab(P, seed=9)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay(out(b))
    hs = slots(lab.roster, a.head, 20)
    first = [table(P, lab.roster, h) for h in hs]
    lab.roster._ranked.clear()
    again = [table(P, lab.roster, h) for h in hs]
    check("fixed.same_table_from_seed", first == again, f"{sum(x != y for x, y in zip(first, again))} of 20 differ")

def t_approvals():

    Poff = Params(**seed_preset("c32"))
    Pon = Params(**seed_preset("c32", distinct_nodes=True))
    lab = Lab(Poff, seats=SEATS, seed=13)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay(out(b))
    c = a.pay(out(b))
    h = c.spent_head()
    ver = verifier_places(Poff, lab.roster, h)
    e = check_epoch(Poff, lab.roster, h)
    good = dict(c.accept)
    one = {s: v for s, v in good.items() if s in ver}
    if len(one) < Poff.u:
        raise RuntimeError(f"lab setup: {len(one)} approvals in hand")
    x, y = ver[0], ver[1]

    lab.roster.epochs[e][y] = lab.roster.epochs[e][x]
    c.accept = dict(good)
    c.accept[y] = c.accept.get(x)
    keep = sorted(s for s in ver if s in good and s not in (x, y))[:Poff.u - 2]
    c.accept = {s: v for s, v in c.accept.items() if s in keep or s in (x, y) or s not in ver}
    off, on = acceptance_ok(Poff, lab.roster, c), acceptance_ok(Pon, lab.roster, c)
    check("approvals.copied_key_counts_once", off is None and on is not None,
          f"switch off: {off or 'counted as two'}; on: {on}")

def main():
    only = sys.argv[1:]
    for t in [f for f in (t_same, t_pays, t_shared, t_fixed, t_approvals) if not only or f.__name__ in only]:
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
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
