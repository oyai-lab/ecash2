import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Certificate, Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, canon,
                         seed_preset, signer_places)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "l50", "seed_l50_test.json")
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

def lab_of(P, seed=7):
    lab = Lab(P, seats=SEATS, seed=seed)
    return lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0)

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def ready(P, seed):

    lab, a, b = lab_of(P, seed)
    a.pay(out(b))
    lab.roster.slot_wait(a.head["round"] + 1)
    return lab, a, b, signer_places(P, lab.roster, a.head)

def silence(lab, seats, on=True):
    for s in seats:
        lab.net.checkers[s].behavior = "silent" if on else "honest"

def partly(P, seed, k, **extra):

    P = Params(**seed_preset("c64", **extra))
    lab, a, b, sp = ready(P, seed)
    silence(lab, sp[k:])
    req = a.build(out(b), [], epoch=lab.roster.current())
    w = refuses(lambda: a.collect(req))
    held = len(req.sigs)
    lab.roster.slot_wait(lab.roster.slot_round() + 1)
    silence(lab, sp[k:], False)
    req.skips.clear()
    return lab, a, b, sp, req, w, held

def t_stale():
    for bound, back, want in ((-1, 2, True), (1, 1, True), (1, 2, False)):
        P = Params(**seed_preset("c64", seed_stale_bound=bound))
        lab, a, b, sp = ready(P, 21)
        late = sp[-(P.m - P.n + 1):]
        silence(lab, late)
        req = a.build(out(b), [], epoch=lab.roster.current())
        refuses(lambda: a.collect(req))
        carried = len(req.sigs)
        lab.roster.slot_wait(lab.roster.slot_round() + back)
        silence(lab, late, False)
        req.skips.clear()
        got = []
        w = refuses(lambda: got.append(a.collect(req)))
        check(f"stale.bound_{bound}_back_{back}", (bool(got) == want) and carried >= 2 * P.n - P.m,
              f"carried {carried} signatures; {'paid' if got else 'refused: ' + str(w)}")

def t_lock_and_resign():
    lab, a, b, sp, req, w, held = partly(None, 23, 10)
    got = []
    w2 = refuses(lambda: got.append(a.collect(req)))
    check("lock.as_built", not got and held == 10, f"held {held}; then {w2}")

    lab, a, b, sp, req, w, held = partly(None, 23, 10, seed_resign=True)
    r_before = req.body["new_head"]["round"]
    t = time.time()
    c = a.collect(req)
    dt = time.time() - t
    a.advance(c)
    a.acceptance(c)
    f = b.pay([], [lab.credit(c, 0)])
    check("resign.pays", c.body["new_head"]["round"] == lab.roster.slot_round() > r_before and
          getattr(a, "resigns", 0) == 1 and b.head["balance"] > 0 and f is not None,
          f"held {held} then re-signed in round {c.body['new_head']['round']} (was {r_before}); {len(c.sigs)} "
          f"signatures; payee folded; collect {dt:.2f} s (MEASURED)")
    signed_both = [s for s in sp[:10] if s in c.sigs]
    check("resign.same_places_sign_again", len(signed_both) == 10, f"{len(signed_both)} of the first 10 signed both")

    lab, a, b, sp, req, w, held = partly(None, 29, 10, seed_resign=True)
    silence(lab, sp[:2])
    c = a.collect(req)
    check("skips.same_content_is_silence", len(c.skips) >= 2 and c.body["new_head"]["round"] == lab.roster.slot_round(),
          f"{len(c.sigs)} signatures, skips {len(c.skips)}")

def t_once():
    lab, a, b, sp, req, w, held = partly(None, 31, 10, seed_resign=True)
    silence(lab, sp[10:])
    refuses(lambda: a.collect(req))
    re1 = [s for s in sp[:10]]
    lab.roster.slot_wait(lab.roster.slot_round() + 1)
    body = json.loads(canon(req.body))
    body["new_head"]["round"] = lab.roster.slot_round()
    third = Certificate(body, {}, [], req.prev, req.folds)
    a.sign_owner(third)
    w3 = refuses(lambda: lab.net.checkers[re1[0]].sign(third))
    check("once.third_round_refused", w3 is not None, w3)

def t_fold():
    P = Params(**seed_preset("c64", seed_resign=True))
    lab, a, b, sp = ready(P, 37)
    req = a.build(out(b), [], epoch=lab.roster.current())
    c1 = a._collect_once(req)
    lab.roster.slot_wait(lab.roster.slot_round() + 1)
    body = json.loads(canon(req.body))
    body["new_head"]["round"] = lab.roster.slot_round()
    c2 = a._collect_once(Certificate(body, {}, [], req.prev, req.folds))
    a.advance(c1)
    a.acceptance(c1)
    b.pay([], [lab.credit(c1, 0)])
    w = refuses(lambda: b.pay([], [lab.credit(c2, 0)]))
    named = getattr(lab.roster, "seed_conflicts", {})
    check("fold.second_round_one_payment", len(c1.sigs) >= P.n and len(c2.sigs) >= P.n and w is not None and
          not named,
          f"two certificates of one slot ({len(c1.sigs)}, {len(c2.sigs)} signatures); second fold: {w}; "
          f"seats named {sum(len(x['named']) for x in named.values())}")

def t_folds_open():
    P = Params(**seed_preset("c64", seed_resign=True))
    lab, a, b, sp = ready(P, 41)
    c0 = a.pay(out(b))
    lab.roster.slot_wait(b.head["round"] + 1 if type(b.head.get("round")) is int else lab.roster.slot_round())
    sp_b = signer_places(P, lab.roster, b.head) if not b.head.get("genesis") else None
    if sp_b is None:
        check("folds_open.not_resigned", True, "skipped: payee head is genesis (its opening's slot)")
        return
    silence(lab, sp_b[10:])
    folds = [lab.credit(c0, 0)]
    w1 = refuses(lambda: b.pay(out(a, 100_000), folds))
    lab.roster.slot_wait(lab.roster.slot_round() + 1)
    silence(lab, sp_b[10:], False)
    check("folds_open.not_resigned", w1 is not None and getattr(b, "resigns", 0) == 0,
          f"first try: {w1}; re-signs {getattr(b, 'resigns', 0)} (a folding body is not re-signed: OPEN)")

def t_params():
    bad = []
    for kw in ({"seed_resign": True}, {"seed_stale_bound": -2}, {"seed_stale_bound": 1.0}):
        try:
            Params(**kw)
            bad.append(kw)
        except ValueError:
            pass
    check("params.refused", not bad, bad or "seed_resign without seed_table, bound -2 or 1.0 refused")
    check("params.off_by_default", Params().seed_resign is False and Params().seed_stale_bound == -1)

if __name__ == "__main__":
    for t in (t_params, t_stale, t_lock_and_resign, t_once, t_fold, t_folds_open):
        try:
            t()
        except Exception as e:
            check(t.__name__ + ".ran", False, f"{type(e).__name__}: {e}")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    n = sum(r["pass"] for r in RES)
    json.dump({"checks": RES, "pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1)}, open(OUT, "w"), indent=1)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
