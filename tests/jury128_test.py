import json
import os
import random
import sys
import time
from math import comb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset, signer_places,
                         verifier_places, head_seed, node_count, signer_overlap, SIGNER_JURY, SEED_PRESETS)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "jury128_test.json")
SEATS = 200

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def P_of(**more):
    return Params(**seed_preset("j128", **more))

def lab_of(P, seed=7, **kw):
    lab = Lab(P, seats=SEATS, seed=seed, **kw)
    return lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def t_preset():
    P = P_of()
    ok = (P.m, P.n, P.v, P.u) == (128, 86, 30, 21) and SIGNER_JURY == (128, 86) and signer_overlap(P) == 44 \
        and P.seed_table and P.distinct_nodes and (Params().m, Params().n) == (81, 75) \
        and all(SEED_PRESETS[k]["m"] == 35 for k in ("c130", "c64", "c32"))
    check("preset.j128", ok, f"m {P.m} n {P.n} v {P.v} u {P.u} overlap {signer_overlap(P)}; default Params "
          f"{Params().n} of {Params().m} unchanged")

def t_jury_and_hashed():
    P = P_of()
    lab, a, b = lab_of(P)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    h = a.head
    e = r.current()
    sp, vp = signer_places(P, r, h), verifier_places(P, r, h)
    check("jury.size_distinct", len(sp) == 128 and len(set(sp)) == 128 and node_count(r, e, sp) == 128 and
          len(vp) == 30 and not set(sp) & set(vp), f"signers {len(sp)}, distinct nodes {node_count(r, e, sp)}, "
          f"checkers {len(vp)}, shared {len(set(sp) & set(vp))}")
    seed = head_seed(P, h, r)
    ranked = r.draw("signers", seed, e, SEATS)
    check("hashed.from_head_seed", sp == list(ranked[:128]),
          "the jury is the head seed's ranking of the epoch's seats, first 128 (one key per seat)")

    x = a.build(out(b, 1_000_000), [], epoch=e).body["new_head"]
    y = a.build(out(b, 2_000_000), [], epoch=e).body["new_head"]
    r.slot_wait(x["round"] + 1)
    same = signer_places(P, r, x) == signer_places(P, r, y) and verifier_places(P, r, x) == verifier_places(P, r, y)
    check("hashed.no_grind_same_slot", same and x != y, f"two bodies, rounds {x['round']} {y['round']}: one jury")
    others = [dict(h, index=h["index"] + j) for j in range(1, 21)]
    diff = sum(signer_places(P, r, x) != sp for x in others)
    check("hashed.other_slots_differ", diff == 20, f"{diff} of 20 later slots draw another jury")

def t_pays():
    P = P_of()
    lab, a, b = lab_of(P, seed=9)
    t = time.time()
    a.pay(out(b))
    c = a.pay(out(b))
    dt = time.time() - t
    sp = set(signer_places(P, lab.roster, c.spent_head()))
    got = len(set(c.sigs) & sp)
    check("pays.two_payments", a.head["index"] == 3 and getattr(a, "accept_error", None) is None and got >= 86,
          f"two payments {dt:.2f} s (MEASURED); signatures from the jury {got} (need 86)")

def t_threshold():
    P = P_of()
    for silent, seed in ((42, 21), (43, 22)):
        lab, a, b = lab_of(P, seed=seed)
        a.pay(out(b))
        r = lab.roster
        r.slot_wait(a.head["round"] + 1)
        sp = signer_places(P, r, a.head)
        quiet = sp[-silent:]
        for s in quiet:
            lab.net.checkers[s].behavior = "silent"
        req = a.build(out(b), [], epoch=r.current())
        w = refuses(lambda: a.collect(req))
        if silent == 42:
            check("threshold.42_silent_pays", w is None and len(set(req.sigs) & set(sp)) >= 86,
                  f"signatures {len(set(req.sigs) & set(sp))}")
        else:
            held = len(req.sigs)
            for s in quiet:
                lab.net.checkers[s].behavior = "honest"
            req.skips.clear()
            again = refuses(lambda: a.collect(req))
            check("threshold.43_silent_stalls_then_pays_same_jury", w is not None and again is None and
                  set(signer_places(P, r, a.head)) == set(sp), f"stalled ({w}); held {held}; then paid")

def t_overlap():
    P = P_of()
    rng = random.Random(3933)
    jury = list(range(P.m))
    least = min(len(set(rng.sample(jury, P.n)) & set(rng.sample(jury, P.n))) for _ in range(20_000))
    worst = len(set(jury[:P.n]) & set(jury[-P.n:]))
    check("overlap.at_least_44", least >= 44 and worst == 44 == signer_overlap(P),
          f"least over 20,000 random pairs {least}; worst case built {worst}")

def t_double():

    P = P_of()
    lab = Lab(P, seats=600, seed=12)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = lab.open_account("c", 0)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    for s in signer_places(P, r, a.head) + verifier_places(P, r, a.head):
        lab.net.checkers[s].behavior = "rotten"
    x = a.collect(a.build(out(b), [], epoch=r.current()))
    a.acceptance(x)
    y = a.collect(a.build(out(c, 2_000_000), [], epoch=r.current()))
    a.acceptance(y)
    b.pay([], [lab.credit(x, 0)])
    why = refuses(lambda: c.pay([], [lab.credit(y, 0)]))
    conf = r.__dict__.get("seed_conflicts", {}).get((a.head["account"], a.head["index"]), {})
    named = set(conf.get("named", []))
    both_sig = set(x.sigs) & set(y.sigs)
    burned = lab.burn_seed_conflicts()
    check("double.second_credit_refused", why is not None and "double spend" in str(why), why)
    check("double.both_signers_named_burned", len(both_sig) >= 44 and both_sig <= named and
          all(s in r.tombstoned for s in named) and len(burned) == 1,
          f"signed both {len(both_sig)} (at least 44); named {len(named)}; burned {len(burned)}")
    lab2 = Lab(P, seats=600, seed=13)
    a2, b2 = lab2.open_account("a", 50_000_000), lab2.open_account("b", 0)
    c2 = lab2.open_account("c", 0)
    a2.pay(out(b2))
    a2.collect(a2.build(out(b2), [], epoch=lab2.roster.current()))
    why2 = refuses(lambda: a2.collect(a2.build(out(c2, 2_000_000), [], epoch=lab2.roster.current())))
    check("double.honest_jury_refuses_second_body", why2 is not None, why2)

def tail(m, k, p):
    return sum(comb(m, i) * p ** i * (1 - p) ** (m - i) for i in range(k, m + 1))

def t_bound():
    t86, t44 = tail(128, 86, 1 / 3), tail(128, 44, 1 / 3)
    check("bound.two_thirds_corrupt_under_1e-14", t86 < 1e-14, f"P[86 of 128 corrupt] = {t86:.3e} (DERIVED)")
    check("bound.overlap_alone_not_enough", 0.4 < t44 < 0.5, f"P[44 of 128 corrupt] = {t44:.3f} (DERIVED)")

if __name__ == "__main__":
    for f in (t_preset, t_overlap, t_bound, t_jury_and_hashed, t_pays, t_threshold, t_double):
        try:
            f()
        except Exception as ex:
            check(f.__name__ + ".crashed", False, repr(ex))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    n_pass = sum(r["pass"] for r in RES)
    with open(OUT, "w") as fh:
        json.dump({"test": "jury128_test", "voice": ["rule", "rule"], "pass": n_pass, "of": len(RES),
                   "seconds": round(time.time() - T0, 1), "checks": RES}, fh, indent=1)
    print(f"{n_pass} of {len(RES)} pass, {time.time() - T0:.1f} s")
    sys.exit(0 if n_pass == len(RES) else 1)
