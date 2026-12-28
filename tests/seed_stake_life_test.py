import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import (Lab, Params, Refused, seed_preset, signer_places, verifier_places,
                         stake_hold_epochs, release_stake)

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "seed_stake_life_test.json")
NEW = ("evidence_lock", "credit_life", "payee_lifetime")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def params(**more):
    base = seed_preset("intro122")
    kw = {k: v for k, v in base.items() if k not in ("m", "n", "v", "u", "table_cap")}
    kw.update(more)
    return Params(**seed_preset("c32", **kw))

def t_preset():
    P, P0 = Params(**seed_preset("intro122")), Params()
    check("preset.intro122_holds_and_checks_life", all(getattr(P, k) is True for k in NEW),
          {k: getattr(P, k) for k in NEW})
    check("preset.params_default_off", all(getattr(P0, k) is False for k in NEW), {k: getattr(P0, k) for k in NEW})
    hold = stake_hold_epochs(P)
    check("preset.hold_covers_spendable_life", hold is not None and hold >= P.lifetime + P.closing_window,
          f"hold {hold} epochs, spendable life {P.lifetime + P.closing_window} (DERIVED from Params)")

def scenario(P, seed=11):
    lab = Lab(P, seats=P.m + P.v + 60, seed=seed)
    r = lab.roster
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c1 = a.pay([{"payee": b.account, "amount": 1_000_000}])
    h = dict(a.head)
    places = set(signer_places(P, r, h)) | set(verifier_places(P, r, h))
    stay = [c for c in lab.checkers if c.seat not in places]

    def epochs(k):
        for _ in range(k):
            r.new_epoch({c.seat: c.vk for c in stay}, {c.seat: (c.bpk, c.bpop) for c in stay},
                        P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                        P.fixes["sign_key_unique"])

    def release():
        n, no = 0, 0
        for s in sorted(places):
            try:
                n += 1 if release_stake(P, r, s) > 0 else 0
            except Refused:
                no += 1
        return n, no

    epochs(P.unbond_epochs + 1)
    early = release()
    hold = stake_hold_epochs(P)
    if hold > P.unbond_epochs:
        epochs(hold - P.unbond_epochs)
    late = release()
    for c in lab.checkers:
        if c.seat in places:
            c.behavior = "rotten"
    r._ranked.clear()
    out = dict(places=len(places), early=early, late=late, now=r.current(), head_epoch=h["epoch"])
    try:
        c2 = a.pay([{"payee": b.account, "amount": 1_000_000}])
        out["second"] = "accepted" if a.head["index"] == h["index"] + 1 else "no new head"
        out["second_epoch"] = a.head["epoch"]
    except Exception as e:
        c2, out["second"] = None, f"{type(e).__name__}: {str(e)[:200]}"
    t = time.perf_counter()
    try:
        out["payee"] = b.deliver_early(c2, 0, 1_000_000) if c2 is not None else "no certificate"
    except Refused as e:
        out["payee"] = "refused: " + str(e)[:200]
    out["payee_s"] = round(time.perf_counter() - t, 3)
    return out, lab, c1

def t_on():
    P = params()
    o, lab, c1 = scenario(P)
    print(json.dumps(o), flush=True)
    check("hold.release_refused_while_head_spendable", o["early"] == (0, o["places"]), o)
    check("hold.released_after_the_hold", o["late"][0] == o["places"], o)
    check("payee.corrupt_table_past_life_refused_by_payee",
          o["second"] == "accepted" and str(o["payee"]).startswith("refused") and ("life" in str(o["payee"]) or "end" in str(o["payee"])), o)

def t_payee_only():
    P = params(credit_life=False)
    o, _, _ = scenario(P)
    print(json.dumps(o), flush=True)
    check("payee.payee_lifetime_alone_refuses", o["second"] == "accepted" and str(o["payee"]).startswith("refused")
          and "lifetime" in str(o["payee"]), o)

def t_off():
    P = params(payee_lifetime=False, credit_life=False)
    o, _, _ = scenario(P)
    print(json.dumps(o), flush=True)
    check("payee.control_off_payee_delivers_past_life", o["second"] == "accepted" and o["payee"] == "deliver", o)

def t_honest():
    P = params()
    lab = Lab(P, seats=P.m + P.v + 60, seed=12)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    t = time.perf_counter()
    got = b.deliver_early(c, 0, 1_000_000)
    check("honest.payment_delivered_with_the_preset", got == "deliver",
          f"payee's check {time.perf_counter() - t:.3f} s (MEASURED, 2-core lab)")

for f in (t_preset, t_on, t_payee_only, t_off, t_honest):
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, f"{type(e).__name__}: {e}")
n = sum(x["pass"] for x in RES)
print(f"{n} of {len(RES)} passed, {time.time() - T0:.0f} s")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "seed_stake_life_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
           "results": RES}, open(OUT, "w"), indent=1)
sys.exit(0 if n == len(RES) else 1)
