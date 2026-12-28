import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, default_params, seed_preset, acceptance_ok,
                         signer_places, verifier_places, head_digest)
from ecash2 import strike
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_restrike_test.json")
LABW = dict(strike_draw=200, strike_need=101)
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 8
_PICK = strike.pick_replacement

class Clk:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)[:600]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail else ""), flush=True)

def t_params():
    check("params.off_in_Params", Params().restrike is False)
    check("params.on_in_intro126", default_params().restrike is True)
    check("params.on_by_hand", Params(**seed_preset("intro126", restrike=True)).restrike is True)
    try:
        Params(restrike=1)
        check("params.refuses_non_bool", False, "accepted")
    except ValueError as e:
        check("params.refuses_non_bool", True, e)

def run(on, together, silent_reps, seed, cap=0, extra=None):
    kw = dict(LABW, restrike=on, strike_together=together, **(extra or {}))
    if cap:
        kw["strike_cap_checker"] = cap
    P = default_params(**kw)
    lab = Lab(P, seats=400, seed=seed)
    clk = Clk()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep, path=None)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    vp = verifier_places(P, lab.roster, a.head)
    sp = set(signer_places(P, lab.roster, a.head))
    quiet = [s for s in vp if s not in sp][-(P.v - P.u + 1):]
    lab.set_behavior(quiet, "silent")
    picked = []

    def pick(*args, **kws):
        y = _PICK(*args, **kws)
        picked.append(y)
        if len(picked) <= silent_reps:
            lab.set_behavior([y], "silent")
        return y

    strike.pick_replacement = pick
    try:
        c0 = clk.t
        cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
    finally:
        strike.pick_replacement = _PICK
    why = acceptance_ok(P, lab.roster, cert)
    slot = head_digest(cert.spent_head())
    folded = None
    if why is None:
        lab.set_behavior(quiet + picked, "honest")
        c2 = shop.pay([], [{"kind": "credit", "cert_obj": cert, "out": 0}])
        folded = acceptance_ok(P, lab.roster, c2) is None
    table = set(signer_places(P, lab.roster, cert.spent_head())) | set(vp)
    return dict(why=why, places_filled=len(got), picked=len(picked), draws=sum(book.drawn.values()),
                struck=len(book.struck_nodes.get(slot, ())), lab_clock_s=clk.t - c0, folded=folded,
                rep_off_table=not (set(got.values()) & table), _ctx=(P, lab, book, cert, quiet, picked))

def arms(name, fn):
    for together in (False, True):
        fn(f"{name}.{'together' if together else 'serial'}", together)

def k_silent():
    D = default_params()
    return D.v - D.u + 1

def t_off():
    def f(n, tg):
        o = run(False, tg, k_silent(), 3)
        TIMES[n] = {k: v for k, v in o.items() if k != "_ctx"}
        check(n + "_waits_after_7_draws", o["why"] is not None and o["draws"] == k_silent() and
              o["places_filled"] == 0, TIMES[n])
    arms("off", f)

def t_on():
    def f(n, tg):
        o = run(True, tg, k_silent(), 3)
        TIMES[n] = {k: v for k, v in o.items() if k != "_ctx"}
        check(n + "_restruck_completes_folds", o["why"] is None and o["draws"] == k_silent() + 1 and
              o["struck"] == k_silent() + 1 and o["places_filled"] == 1 and o["folded"] and o["rep_off_table"],
              TIMES[n])
    arms("on", f)

def t_once():
    def f(n, tg):
        o = run(True, tg, 1, 5)
        TIMES[n] = {k: v for k, v in o.items() if k != "_ctx"}
        P, lab, book, cert, quiet, picked = o["_ctx"]
        from ecash2.strike import acceptor_links, replaced_acceptors
        links, ra = acceptor_links(P, lab.roster, cert), replaced_acceptors(P, lab.roster, cert)
        check(n + "_two_draws_one_place_once", o["why"] is None and o["draws"] == 2 and o["places_filled"] == 1
              and len(links) == 1 and len(ra) == 1 and o["folded"], f"{TIMES[n]}; links {len(links)}, places {ra}")
    arms("once", f)

def t_cap():
    def f(n, tg):
        o = run(True, tg, 2, 5, cap=2)
        TIMES[n] = {k: v for k, v in o.items() if k != "_ctx"}
        check(n + "_waits_at_cap_no_third_draw", o["why"] is not None and o["draws"] == 2 and o["picked"] == 2,
              TIMES[n])
    arms("cap", f)

def t_none():
    def f(n, tg):
        a, b = run(True, tg, 0, 7), run(False, tg, 0, 7)
        check(n + "_same_one_draw", a["why"] is None and b["why"] is None and a["draws"] == b["draws"] == 1 and
              a["struck"] == b["struck"] == 1, f"on {a['draws']} draws, off {b['draws']}")
    arms("none", f)

def t_who():

    for on in (False, True):
        o = run(on, False, 1, 3)
        P, lab, book, cert, quiet, picked = o["_ctx"]
        head = cert.spent_head()
        vp = verifier_places(P, lab.roster, head)
        slot = head_digest(head)
        x = next(s for s in vp if s in book.struck_nodes.get(slot, ()))
        place = P.m + vp.index(x)
        last = strike.ver_target(P, book, slot, x)
        stray = next(s for s in sorted(lab.roster.epochs[lab.roster.current()])
                     if s not in vp and s not in picked and s not in lab.roster.tombstoned
                     and s not in signer_places(P, lab.roster, head))
        names = {"stray": stray} if on else {"stray": stray, "replacement": picked[0]}
        if on:
            names["struck_link"] = picked[0]
        for what, seat in names.items():
            ok = False
            try:
                book.clock.t += 10_000
                req = book.open_request(seat, slot, place)
                book.publish_randomness(req)
                book.clock.t += 10_000
                book.strike_accept(req, cert, {})
            except Refused as e:
                ok = ("hold that verifier place" in str(e) or "already burned" in str(e) or "cap" in str(e)
                      or "already struck in this slot" in str(e))
                detail = str(e)
            else:
                detail = "accepted"
            check(f"who.{'on' if on else 'off'}.{what}_refused", ok, detail)
        if on:
            check("who.on.last_is_second_replacement", last == picked[1] if len(picked) > 1 else False,
                  f"last {last}, picked {picked}")

def t_who_alone():

    o = run(True, False, 1, 3, extra=dict(strike_once=False, strike_slot=False))
    P, lab, book, cert, quiet, picked = o["_ctx"]
    head = cert.spent_head()
    vp = verifier_places(P, lab.roster, head)
    slot = head_digest(head)
    x = next(s for s in vp if s in book.struck_nodes.get(slot, ()))
    place = P.m + vp.index(x)
    try:
        book.clock.t += 10_000
        req = book.open_request(picked[0], slot, place)
        book.publish_randomness(req)
        book.clock.t += 10_000
        book.strike_accept(req, cert, {})
    except Refused as e:
        detail = str(e)
        ok = "hold that verifier place" in detail or "already burned" in detail
    else:
        ok, detail = False, "accepted"
    check("who_alone.once_slot_off.struck_link_refused_by_restrike", ok and not P.strike_once and not P.strike_slot, detail)

def t_latency(n=N):
    ar = {}
    for arm, kw in (("off", dict(restrike=False)), ("on", dict(restrike=True))):
        P = default_params(**kw)
        lab = Lab(P, seats=400, seed=41)
        ar[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = ({"off": [], "on": []} for _ in range(2))
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = ar[arm]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tp[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_off, t_on, t_once, t_cap, t_none, t_who, t_who_alone, t_latency)
          if not ONLY or g.__name__ in ONLY]:
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
if not ONLY:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"test": "gapA_restrike_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1, default=str)
sys.exit(0 if passed == len(RES) else 1)
