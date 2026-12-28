import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Proof, Refused, Silent, Stall, DoubleSpendCaught, seed_preset, signer_places,
                         verifier_places, head_seed)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_table_test.json")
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

def lab_of(P, seed=7, **kw):
    lab = Lab(P, seats=SEATS, seed=seed, **kw)
    return lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def t_presets():
    for name, (v, u) in (("c128", (128, 86)), ("c130", (130, 87)), ("c64", (64, 52)), ("c32", (32, 26))):
        P = Params(**seed_preset(name))
        lab, a, b = lab_of(P)
        t = time.time()
        a.pay(out(b))
        c = a.pay(out(b))
        sp, vp = signer_places(P, lab.roster, c.spent_head()), verifier_places(P, lab.roster, c.spent_head())
        ok = (P.m, P.n, P.v, P.u) == (35, 31, v, u) and len(sp) == 35 and len(vp) == v and not set(sp) & set(vp) \
            and getattr(a, "accept_error", None) is None and a.head["index"] == 3
        check(f"presets.{name}", ok, f"m {P.m} n {P.n} v {P.v} u {P.u}; two payments {time.time() - t:.2f} s (MEASURED)")

def t_unknown():
    P = Params(**seed_preset("c64"))
    lab, a, b = lab_of(P)
    a.pay(out(b))
    r = lab.roster
    head = a.head
    rounds = len(r.__dict__.get("slot_rounds", []))
    why = refuses(lambda: head_seed(P, head, r))
    check("unknown.after_purchase_before_round", why is not None and rounds == head["round"] + 1,
          f"rounds out {rounds}, head round {head['round']}: {why}")

    body = a.build(out(b), [], epoch=r.current())
    nh = body.body["new_head"]
    why = refuses(lambda: head_seed(P, nh, r))
    check("unknown.while_buying", why is not None and nh["round"] == r.slot_round(), why)
    cert = a.collect(body)
    a.advance(cert)
    a.acceptance(cert)
    why = refuses(lambda: signer_places(P, r, a.head))
    check("unknown.at_acceptance", why is not None and getattr(a, "accept_error", None) is None, why)
    r.slot_wait(a.head["round"] + 1)
    check("unknown.after_round", refuses(lambda: signer_places(P, r, a.head)) is None)

    lab2, a2, b2 = lab_of(P, seed=8)
    a2.pay(out(b2))
    r2 = lab2.roster
    body = a2.build(out(b2), [], epoch=r2.current())
    r2.slot_wait(r2.slot_round() + 1)
    why = refuses(lambda: a2.collect(body))
    check("unknown.stale_round_refused_by_signers", why is not None and "current round" in str(why), why)
    lab3, a3, b3 = lab_of(P, seed=9)
    a3.pay(out(b3))
    body = a3.build(out(b3), [], epoch=lab3.roster.current())
    body.body["new_head"]["round"] += 1
    why = refuses(lambda: a3.collect(body))
    check("unknown.future_round_refused", why is not None, why)

    lab4, a4, b4 = lab_of(P, seed=10)
    a4.pay(out(b4))
    cert = a4.collect(a4.build(out(b4), [], epoch=lab4.roster.current()))
    a4.advance(cert)
    lab4.roster.slot_wait(lab4.roster.slot_round() + 1)
    why = refuses(lambda: a4.acceptance(cert))
    check("unknown.acceptance_after_round_moves", why is None and getattr(a4, "accept_error", None) is None, why)

def t_no_grind():
    P = Params(**seed_preset("c64"))
    lab, a, b = lab_of(P)
    a.pay(out(b))
    r = lab.roster
    x = a.build(out(b, 1_000_000), [], epoch=r.current()).body["new_head"]
    y = a.build(out(b, 2_000_000), [], epoch=r.current()).body["new_head"]
    r.slot_wait(x["round"] + 1)
    same = signer_places(P, r, x) == signer_places(P, r, y) and verifier_places(P, r, x) == verifier_places(P, r, y)
    check("no_grind.two_bodies_one_table", same and x != y, f"rounds {x['round']} {y['round']}")

def t_fixed():
    P = Params(**seed_preset("c64"))
    lab, a, b = lab_of(P)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    sp0, vp0 = signer_places(P, r, a.head), verifier_places(P, r, a.head)
    r.new_epoch(dict(r.epochs[-1]), {c.seat: (c.bpk, c.bpop) for c in lab.checkers})
    sp1, vp1 = signer_places(P, r, a.head), verifier_places(P, r, a.head)
    check("fixed.same_table_next_epoch", (sp0, vp0) == (sp1, vp1))
    lab, a, b = lab_of(P, seed=11)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    sp = signer_places(P, r, a.head)
    quiet = sp[:P.m - P.n + 1]
    for s in quiet:
        lab.net.checkers[s].behavior = "silent"
    h0 = dict(a.head)
    w1 = refuses(lambda: a.pay(out(b)))
    w2 = refuses(lambda: a.pay(out(b)))
    check("fixed.stall_past_skip_limit", w1 is not None and w2 is not None and a.head == h0 and
          signer_places(P, r, a.head) == sp, f"{w1} | {w2}")
    for s in quiet:
        lab.net.checkers[s].behavior = "honest"
    c = a.pay(out(b))

    lab, a, b = lab_of(P, seed=14)
    a.pay(out(b))
    r2 = lab.roster
    r2.slot_wait(a.head["round"] + 1)
    sp2 = signer_places(P, r2, a.head)
    late = sp2[-(P.m - P.n + 1):]
    for s in late:
        lab.net.checkers[s].behavior = "silent"
    req = a.build(out(b), [], epoch=r2.current())
    w = refuses(lambda: a.collect(req))
    carried = len(req.sigs)
    r2.slot_wait(r2.slot_round() + 2)
    for s in late:
        lab.net.checkers[s].behavior = "honest"
    req.skips.clear()
    got = a.collect(req)
    a.advance(got)
    a.acceptance(got)
    check("fixed.same_request_after_rounds", w is not None and carried >= 2 * P.n - P.m and
          got.spent_head()["round"] < r2.slot_round() and getattr(a, "accept_error", None) is None,
          f"stalled ({w}); carried {carried} signatures; then paid on the same table")

    for seed, move in ((15, False), (16, True)):
        lab, a, b = lab_of(P, seed=seed)
        a.pay(out(b))
        r3 = lab.roster
        r3.slot_wait(a.head["round"] + 1)
        sp3 = signer_places(P, r3, a.head)
        for s in sp3[:P.m - P.n + 1]:
            lab.net.checkers[s].behavior = "silent"
        req = a.build(out(b), [], epoch=r3.current())
        w = refuses(lambda: a.collect(req))
        carried = len(req.sigs)
        if move:
            r3.slot_wait(r3.slot_round() + 1)
        for s in sp3[:P.m - P.n + 1]:
            lab.net.checkers[s].behavior = "honest"
        req.skips.clear()
        again = refuses(lambda: a.collect(req))
        if not move:
            check("fixed.partial_stall_resent_same_round", w is not None and again is None,
                  f"signatures the payer held {carried}; resent in the same round: paid on the same table")
        else:
            check("fixed.partial_stall_after_round_refused_OPEN", w is not None and again is not None,
                  f"signatures the payer held {carried}; resent after the round moved: {again}")
    signed = {s.get("seat") if isinstance(s, dict) else s for s in (c.sigs.values() if isinstance(c.sigs, dict)
                                                                     else c.sigs)}
    check("fixed.pays_on_same_table", c.spent_head() == h0 and signer_places(P, r, c.spent_head()) == sp and
          getattr(a, "accept_error", None) is None, f"signatures {len(c.sigs)}, kinds {sorted(map(str, signed))[:2]}")

def t_cap():
    P = Params(**seed_preset("c32", payment_cap=10_000_000_000))
    lab, a, b = lab_of(P, stake=100_000_000_000_000)
    w = lab.wire(a.account, 6_000_000_000)
    a.pay([], [w])
    why = refuses(lambda: a.pay(out(b, 2_900_000_000)))
    check("cap.over_table_cap_refused", why is not None and "table cap" in str(why), why)
    c = a.pay(out(b, 2_700_000_000))
    body = json.loads(json.dumps(c.body))
    body["outputs"][0]["amount"] = 2_900_000_000
    body["new_head"]["balance"] -= 200_000_000
    why = Proof.check(P, body, [], lab.roster)
    check("cap.fold_recheck_refuses", why is not None and "table cap" in why, why)

def t_double_spend():

    P = Params(**seed_preset("c32"))
    lab, a, b = lab_of(P, seed=12)
    c = lab.open_account("c", 0)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    t = signer_places(P, r, a.head) + verifier_places(P, r, a.head)
    for s in t:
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
    both_acc = set(x.accept or {}) & set(y.accept or {})
    burned = lab.burn_seed_conflicts()
    check("double_spend.second_credit_refused_at_fold", why is not None and "double spend" in str(why), why)
    check("double_spend.overlap_named_and_burned", named and named == both_sig | both_acc and
          all(s in r.tombstoned for s in named) and len(burned) == 1,
          f"named {len(named)}: signed both {len(both_sig)}, approved both {len(both_acc)}; tombstoned "
          f"{sum(s in r.tombstoned for s in named)}")
    lab2, a2, b2 = lab_of(P, seed=13)
    c2 = lab2.open_account("c", 0)
    a2.pay(out(b2))
    a2.collect(a2.build(out(b2), [], epoch=lab2.roster.current()))
    why2 = refuses(lambda: a2.collect(a2.build(out(c2, 2_000_000), [], epoch=lab2.roster.current())))
    check("double_spend.honest_table_refuses_second_body", why2 is not None, why2)

def t_off_round():
    P = Params()
    lab = Lab(P, seats=120, seed=3)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = a.pay(out(b))
    body = json.loads(json.dumps(c.body))
    body["new_head"]["round"] = 0
    why = Proof.check(P, body, [], lab.roster)
    check("off_round.refused", why is not None and "do not read" in why, why)

def t_params():
    bad = []

    for k, v in (("strike", True), ("epoch_rand", True), ("balanced_ops", 5)):
        try:
            Params(**seed_preset("c128", **{k: v}))
            bad.append(k)
        except ValueError:
            pass
    check("params.clashes_refused", not bad, bad)

def t_fee():

    from ecash2.core import SEED_SLOT_FEE, fee_for
    for name in ("c128", "c130", "c64", "c32"):
        P = Params(**seed_preset(name))
        check(f"fee.{name}_floor", P.min_fee == SEED_SLOT_FEE == 1_000 and fee_for(P, out(_B, 1)) == 1_000
              and fee_for(P, out(_B, 10_000_000)) == 20_000, f"min_fee {P.min_fee}")
    P = Params(**seed_preset("c64"))
    lab, a, b = lab_of(P, seed=12)
    a.pay(out(b))
    small = out(b, 1_000)
    why = refuses(lambda: a.collect(a.build(small, [], fee=999, epoch=lab.roster.current())))
    check("fee.below_slot_fee_refused", why is not None, why)
    c = a.pay(small)
    check("fee.slot_fee_pays", getattr(a, "accept_error", None) is None and c.body["fee"] == 1_000,
          f"fee {c.body['fee']}")

class _Acct:
    account = "x"

_B = _Acct()

def main():
    for t in (t_params, t_off_round, t_presets, t_unknown, t_no_grind, t_fixed, t_cap, t_double_spend, t_fee):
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
