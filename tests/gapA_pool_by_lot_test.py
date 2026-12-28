import dataclasses
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import core
from ecash2.core import (Checker, Lab, Params, Refused, default_params, seed_preset,
                         acceptance_ok, named_signer_places, named_verifier_places)
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_pool_by_lot_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 4

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_on", D.pool_by_lot is True and D.tier_pools is True and D.seat_lot is True)
    check("params.off_in_Params", P0.pool_by_lot is False)
    check("params.earlier_intro126_by_override", default_params(pool_by_lot=False).pool_by_lot is False)
    check("params.tier_pools_off_leaves_it_off", Params(**seed_preset("intro126", tier_pools=False)).pool_by_lot is False)
    try:
        Params(**seed_preset("intro126", tier_pools=False, pool_by_lot=True))
        check("params.refused_without_tier_pools", False, "accepted")
    except ValueError as e:
        check("params.refused_without_tier_pools", "pool_by_lot" in str(e), e)

def slots(P, r, head, n=20):
    ok, why, seats = 0, "", set()
    for j in range(n):
        h = dict(head, index=head["index"] + j)
        try:
            seats |= set(named_signer_places(P, r, h)) | set(named_verifier_places(P, r, h))
            ok += 1
        except Refused as x:
            why = why or str(x)
    return ok, why, seats

def grown(on, seats=330, added=170, seed=7):
    P = default_params(pool_by_lot=on)
    lab = Lab(P, seats=seats, seed=seed)
    r, tp = lab.roster, lab.roster.tier_pools
    a, shop = lab.open_account("a", 10_000_000), lab.open_account("shop", 0)
    e0 = r.current()
    before = {"slots": slots(P, r, dict(a.head, epoch=e0))[0],
              "places": (named_signer_places(P, r, a.head), named_verifier_places(P, r, a.head))}
    tier = tp.tier_of_account(a.account)
    st = next(r.stake[c.seat] for c in lab.checkers if tp.tier_of_seat(r, e0, c.seat) == tier)
    for i in range(added):
        c = Checker(f"n{i:05d}", lab.P, lab.roster, lab.net, None)
        lab.checkers.append(c)
        lab.net.add(c)
        r.stake[c.seat] = st
        if lab.gf is not None:
            lab.gf.install(c, fresh=True)
    cs = lab.checkers
    r.new_epoch({c.seat: c.vk for c in cs}, {c.seat: (c.bpk, c.bpop) for c in cs}, P.fixes["proof_of_possession"],
                P.fixes["tombstone"], P.fixes["bls_key_unique"], P.fixes["sign_key_unique"])
    return P, lab, a, shop, tier, before

def t_same():

    P = default_params()
    lab = Lab(P, seats=400, seed=11)
    a = lab.open_account("a", 10_000_000)
    r, tp = lab.roster, lab.roster.tier_pools
    e, lb = r.current(), core.lot_bound(P, r, a.head)
    check("same.deal_is_the_epochs_own", tp.layout(r, e, lb) is tp.layout(r, e), f"lot bound {lb}")
    out = {}
    for on in (True, False):
        Q = dataclasses.replace(P, pool_by_lot=on)
        r._ranked.clear()
        out[on] = [(tuple(named_signer_places(Q, r, dict(a.head, index=a.head["index"] + j))),
                    tuple(named_verifier_places(Q, r, dict(a.head, index=a.head["index"] + j)))) for j in range(8)]
    check("same.places_unchanged_on_and_off", out[False] == out[True], "8 slots at 400 seats, one lab")

def t_grown():
    for on in (False, True):
        P, lab, a, shop, tier, before = grown(on)
        r, tp = lab.roster, lab.roster.tier_pools
        e1 = r.current()
        pools_now = [len(p) for p in tp.layout(r, e1)["pools"][tier]]
        ok, why, seats = slots(P, r, dict(a.head, epoch=e1))
        lb = core.lot_bound(P, r, a.head)
        if not on:
            check("grown.off_old_account_refused", ok == 0 and len(pools_now) >= 2,
                  f"{ok} of 20; pools {pools_now}; {why}")
            continue
        check("grown.on_old_account_draws", ok == 20, f"{ok} of 20; epoch pools {pools_now}; {why}")
        check("grown.on_seats_numbered_by_the_beacon", seats and all(r.lot_epoch.get(s, 99) <= lb for s in seats),
              f"{len(seats)} seats, lot bound {lb}")
        check("grown.on_seats_of_the_accounts_tier", all(tp.tier_of_seat(r, e1, s) == tier for s in seats), tier)
        b = lab.open_account("b", 10_000_000)
        lb_b = core.lot_bound(P, r, b.head)
        check("grown.on_new_account_uses_the_epochs_own_deal", tp.layout(r, e1, lb_b) is tp.layout(r, e1),
              f"lot bound {lb_b}")
        okb, whyb, _ = slots(P, r, dict(b.head, epoch=e1))
        check("grown.on_new_account_draws", okb == 20, f"{okb} of 20; {whyb}")
        t = time.perf_counter()
        try:
            c = a.pay([{"payee": shop.account, "amount": 10_000}])
            why_pay = acceptance_ok(P, r, c)
            c2 = shop.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}]) if why_pay is None else None
            why_fold = acceptance_ok(P, r, c2) if c2 is not None else "not paid"
        except Exception as x:
            why_pay, why_fold = repr(x), "not paid"
        TIMES["grown_pay_and_fold_s"] = time.perf_counter() - t
        check("pay.on_old_account_pays_after_growth", why_pay is None, why_pay)
        check("pay.on_payee_folds", why_fold is None, why_fold)

def t_latency(n=N):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = default_params(pool_by_lot=on)
        lab = Lab(P, seats=400, seed=41)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp_, tf = ({"off": [], "on": []} for _ in range(2))
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tp_[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": statistics.median(tp_[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp_}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_same, t_grown, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".ran", False, repr(e))
n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as fh:
    json.dump({"test": "gapA_pool_by_lot_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process; lab tier layout and seat counts ASSUMED",
               "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
