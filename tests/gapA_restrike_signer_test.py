import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, Certificate, default_params, seed_preset,
                         acceptance_ok, signer_places, verifier_places, head_digest, valid_signers)
from ecash2 import strike
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_restrike_signer_test.json")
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

def k_silent():
    D = default_params()
    return D.m - D.n + 1

def run(on, silent_reps, seed, cap=0, extra=None):
    kw = dict(LABW, restrike_signer=on, **(extra or {}))
    if cap:
        kw["strike_cap"] = cap
    P = default_params(**kw)
    lab = Lab(P, seats=400, seed=seed)
    clk = Clk()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep, path=None)
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    vp = set(verifier_places(P, lab.roster, a.head))
    sp = signer_places(P, lab.roster, a.head)
    quiet = [s for s in sp if s not in vp][-k_silent():]
    lab.set_behavior(quiet, "silent")
    picked = []

    def pick(*args, **kws):
        y = _PICK(*args, **kws)
        picked.append(y)
        if len(picked) <= silent_reps:
            lab.set_behavior([y], "silent")
        return y

    strike.pick_replacement = pick
    cert, why, got = None, None, {}
    try:
        c0 = clk.t
        try:
            cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
        except Exception as e:
            why = f"{type(e).__name__}: {e}"
    finally:
        strike.pick_replacement = _PICK
    slot = head_digest(a.head if cert is None else cert.spent_head())
    folded = None
    if cert is not None:
        lab.set_behavior(quiet + picked, "honest")
        c2 = shop.pay([], [{"kind": "credit", "cert_obj": cert, "out": 0}])
        folded = acceptance_ok(P, lab.roster, c2) is None
    table = set(sp) | vp
    return dict(why=why, done=cert is not None, places_filled=len(got), picked=len(picked),
                draws=sum(book.drawn.values()), struck=len(book.struck_nodes.get(slot, ())), lab_clock_s=clk.t - c0,
                folded=folded, rep_off_table=not (set(got.values()) & table), _ctx=(P, lab, book, cert, quiet, picked))

def t_params():
    D = default_params()
    check("params.off_in_Params", Params().restrike_signer is False and Params().strike_cap == 2)
    check("params.intro126", D.restrike_signer is True and D.restrike is True and D.strike_cap == 29 and
          D.strike_cap_checker == 13, f"restrike_signer {D.restrike_signer}, restrike {D.restrike}, "
          f"strike_cap {D.strike_cap}, strike_cap_checker {D.strike_cap_checker}")
    E = Params(**seed_preset("intro126", restrike=False, restrike_signer=False, strike_cap=2))
    check("params.earlier_by_hand", not E.restrike_signer and not E.restrike and E.strike_cap == 2)
    try:
        Params(restrike_signer=1)
        check("params.refuses_non_bool", False, "accepted")
    except ValueError as e:
        check("params.refuses_non_bool", True, e)

def keep(n, o):
    TIMES[n] = {k: v for k, v in o.items() if k != "_ctx"}

def t_off():
    o = run(False, k_silent(), 3, cap=50)
    keep("off", o)
    check("off.waits_after_43_draws", not o["done"] and o["draws"] == k_silent() and o["places_filled"] == 0
          and o["struck"] == k_silent(), TIMES["off"])

def t_on():
    o = run(True, k_silent(), 3, cap=50)
    keep("on", o)
    check("on.restruck_completes_folds", o["done"] and o["draws"] == k_silent() + 1 and o["places_filled"] == 1
          and o["folded"] and o["rep_off_table"], TIMES["on"])
    P, lab, book, cert, quiet, picked = o["_ctx"]
    if cert is None:
        return
    sp = signer_places(P, lab.roster, cert.spent_head())
    slot = head_digest(cert.spent_head())
    links = strike.signer_links(P, lab.roster, cert, sp)
    rp = strike.replaced_places(P, lab.roster, cert, sp)
    x = next(iter(links)) if links else None
    chain = strike.rep_links(P, book, slot, x, again=True) if x else []
    check("on.one_place_by_its_second_link_counted_once", len(links) == 1 and len(rp) == 1 and len(chain) == 2
          and links[x][0] == chain[1][0] == picked[-1], f"links {len(links)}, chain {len(chain)}, places {len(rp)}")
    vs = valid_signers(P, lab.roster, cert, sp)
    check("on.valid_signers_place_once", vs.count(x) == 1 and len(vs) == len(set(vs)) and len(vs) == P.n,
          f"{len(vs)} places")

    y1 = chain[0][0] if chain else None
    try:
        lab.set_behavior([y1], "honest")
        lab.net.checkers[y1].sign(Certificate(cert.body, dict(cert.sigs), list(cert.skips), cert.prev, cert.folds,
                                              cert.accept, cert.owner, cert.releases), for_node=x)
        check("first.struck_link_refused", False, "signed")
    except (Refused, Silent) as e:
        check("first.struck_link_refused", "last replacement standing" in str(e) or "burned" in str(e)
              or "not the replacement" in str(e), e)

def t_once():

    a, b = run(True, 1, 5), run(False, 1, 5)
    check("once.same_two_draws_completes", a["done"] and b["done"] and a["draws"] == b["draws"] == 2 and
          a["folded"] and b["folded"], f"on {a['draws']} draws, off {b['draws']}")

def t_cap():
    o = run(True, 2, 5, cap=2)
    keep("cap", o)
    check("cap.waits_at_cap_no_third_draw", not o["done"] and o["draws"] == 2 and o["picked"] == 2, TIMES["cap"])

def t_cap29():
    o = run(True, 29, 9)
    keep("cap29", o)
    check("cap29.waits_after_29_draws", not o["done"] and o["draws"] == 29 and o["picked"] == 29, TIMES["cap29"])

def t_none():
    a, b = run(True, 0, 7), run(False, 0, 7)
    check("none.same_one_draw", a["done"] and b["done"] and a["draws"] == b["draws"] == 1 and
          a["struck"] == b["struck"] == 1, f"on {a['draws']} draws, off {b['draws']}")

def t_who():

    for on in (False, True):
        o = run(on, 1, 3)
        P, lab, book, cert, quiet, picked = o["_ctx"]
        head = cert.spent_head()
        sp = signer_places(P, lab.roster, head)
        slot = head_digest(head)
        x = next(s for s in sp if s in book.struck_nodes.get(slot, ()))
        place = sp.index(x)
        stray = next(s for s in sorted(lab.roster.epochs[lab.roster.current()])
                     if s not in sp and s not in picked and s not in lab.roster.tombstoned
                     and s not in verifier_places(P, lab.roster, head))
        names = {"stray": stray, "struck_link": picked[0]}
        for what, seat in names.items():
            ok = False
            try:
                book.clock.t += 10_000
                req = book.open_request(seat, slot, place)
                book.publish_randomness(req)
                book.clock.t += 10_000
                book.strike_cert(req, cert, {})
            except Refused as e:
                ok = ("hold that place" in str(e) or "already burned" in str(e) or "cap" in str(e)
                      or "already struck in this slot" in str(e) or "'no answer'" in str(e))
                detail = str(e)
            else:
                detail = "accepted"
            check(f"who.{'on' if on else 'off'}.{what}_refused", ok, detail)
        if on:
            last = strike.sig_target(P, book, slot, x)
            check("who.on.target_is_last_link", last == strike.rep_links(P, book, slot, x, again=True)[-1][0],
                  f"last {last}, picked {picked}")

def t_latency(n=N):
    ar = {}
    for arm, kw in (("off", dict(restrike=False, restrike_signer=False, strike_cap=2)), ("on", {})):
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
for f in [g for g in (t_params, t_off, t_on, t_once, t_cap, t_cap29, t_none, t_who, t_latency)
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
    json.dump({"test": "gapA_restrike_signer_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1, default=str)
sys.exit(0 if passed == len(RES) else 1)
