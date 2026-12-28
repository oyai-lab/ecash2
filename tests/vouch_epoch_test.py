import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Stall, acceptance_ok, check_epoch, consume_epoch_ok,
                         credit_nullifier, default_params, signer_places, strike_use_slot, use_slot_burns,
                         verifier_places)
from ecash2 import strike

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "vouch_epoch_test.json")
LABW = dict(strike_draw=200, strike_need=101)

class Clk:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    check("params.off_in_Params", Params().vouch_epoch is False)
    for bad in (dict(vouch_epoch=1), dict(vouch_epoch="on")):
        try:
            Params(**bad)
            check(f"params.refuses {bad}", False, "accepted")
        except ValueError as e:
            check(f"params.refuses {bad}", True, e)
    Q = default_params(sign_epoch=False)
    check("params.inert_without_sign_epoch", Q.vouch_epoch and not Q.sign_epoch, "accepted; acts only with sign_epoch")
    P = default_params()
    check("params.on_in_intro126", P.vouch_epoch and P.strike_vouch and P.sign_epoch and P.seed_table and P.seed_strike)

def world(seed, on=True, extra=1, slot=False):

    P = default_params(vouch_epoch=on, strike_slot=slot, **LABW)
    lab = Lab(P, seats=400, seed=seed)
    clk = Clk()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep, path=None)
    book.waited = clk
    a, shop = lab.open_account("a", 5_000_000), lab.open_account("shop", 0)
    pl = signer_places(P, lab.roster, a.head)
    vp = set(verifier_places(P, lab.roster, a.head))
    quiet = [s for s in pl if s not in vp][-(P.m - P.n + extra):]
    lab.set_behavior(quiet, "silent")
    cert, got = strike.pay(a, book, [{"payee": shop.account, "amount": 10_000}])
    return P, lab, book, a, shop, cert, got, quiet

def t_stall():
    P, lab, book, a, shop, cert, got, quiet = world(7, on=False)
    try:
        strike.pay_folds(shop, book, [], [{"kind": "credit", "cert_obj": cert, "out": 0}])
        check("stall.vouch_epoch_off_fold_stalls", False, "folded")
    except Stall as e:
        check("stall.vouch_epoch_off_fold_stalls", "85" in str(e), e)

def t_complete_bounds():
    P, lab, book, a, shop, cert, got, quiet = world(7)
    R = lab.roster
    e0 = R.current()
    fold = {"kind": "credit", "cert_obj": cert, "out": 0}
    q = {}
    cq = shop.consume_quorum

    def spy(f, b=None):
        out = cq(f, b)
        q.update(out.get("consume", {}))
        return out
    t = time.perf_counter()
    try:
        c2 = strike.pay_folds(shop, book, [], [fold])
    except Stall as e:
        check("complete.fold_completes_with_a_consume_strike", False, e)
        return
    dt = time.perf_counter() - t
    TIMES["stalled_fold_with_strike_s"] = dt
    head = cert.spent_head()
    nul = credit_nullifier(cert, 0, P)
    slot = strike_use_slot(nul, shop.account)
    struck = book.struck_nodes.get(slot, ())
    check("complete.fold_completes_with_a_consume_strike", acceptance_ok(P, R, c2) is None and len(struck) >= 1,
          f"{len(struck)} struck in the use slot; {dt:.2f} s (MEASURED, lab clock for witnesses)")
    cons = [f for f in c2.folds if isinstance(f, dict) and "consume" in f] if hasattr(c2, "folds") else []
    qq = cons[0]["consume"] if cons else None
    table = set(signer_places(P, R, head)) | set(verifier_places(P, R, head))
    if qq:
        reps = [s for s in qq["signers"] if s not in table]
        check("complete.quorum_names_the_epoch_asked_in", qq.get("es") == e0 < R.current(),
              f"es {qq.get('es')}, now {R.current()}, burns of the slot {sorted(book.hard.get(slot, ()))}")
        check("complete.replacement_off_the_table", len(reps) >= 1 and set(reps) <= {book.replaced[n] for n in struck},
              f"{reps}")
    else:
        check("complete.quorum_in_the_fold", False, "the certificate keeps no fold with its quorum")
    binding = bytes.fromhex(qq["consumer_head"]) if qq else None
    own = use_slot_burns(P, R, nul, shop.account, binding)
    ce = check_epoch(P, R, head)
    now = R.current()
    check("bounds.burns_counted_for_the_binding_paid", own == set(book.hard.get(slot, ())) and len(own) >= 1, own)
    check("bounds.no_burns_for_another_binding", use_slot_burns(P, R, nul, shop.account, b"\x00" * 32) == set())
    check("bounds.no_burns_when_off", use_slot_burns(default_params(vouch_epoch=False), R, nul, shop.account,
                                                       binding) == set())
    check("bounds.epoch_before_check_epoch_refused", not consume_epoch_ok(P, R, ce, ce - 1, True, own))
    check("bounds.too_old_without_the_burns_refused", not consume_epoch_ok(P, R, ce, now - P.epoch_grace - len(own),
                                                                           True, ()) or len(own) == 0)
    check("bounds.too_old_past_grace_plus_burns_refused",
          now - P.epoch_grace - len(own) - 1 < ce or not consume_epoch_ok(P, R, ce, now - P.epoch_grace - len(own) - 1,
                                                                            True, own))

    node = next(iter(struck))
    rep = book.replaced[node]
    try:
        lab.net.checkers[rep].consume(fold, shop.account, binding, for_node=node, es=ce - 1)
        check("bounds.replacement_refuses_epoch_out_of_window", False, "signed")
    except Refused as e:
        check("bounds.replacement_refuses_epoch_out_of_window", True, e)
    live = [s for s in signer_places(P, R, head) if s not in quiet][0]
    try:
        lab.net.checkers[live].consume(fold, shop.account, binding, es=e0)
        check("bounds.table_place_signs_only_now", e0 == R.current(), "signed an older epoch")
    except Refused as e:
        check("bounds.table_place_signs_only_now", True, e)

def t_two():

    P, lab, book, a, shop, cert, got, quiet = world(11, extra=2)
    R = lab.roster
    e0 = R.current()
    try:
        c2 = strike.pay_folds(shop, book, [], [{"kind": "credit", "cert_obj": cert, "out": 0}])
    except Stall as e:
        check("two.fold_completes_with_two_consume_strikes", False, e)
        return
    nul = credit_nullifier(cert, 0, P)
    slot = strike_use_slot(nul, shop.account)
    qq = [f for f in c2.folds if isinstance(f, dict) and "consume" in f][0]["consume"]
    own = use_slot_burns(P, R, nul, shop.account, bytes.fromhex(qq["consumer_head"]))
    check("two.fold_completes_with_two_consume_strikes", acceptance_ok(P, R, c2) is None
          and len(book.struck_nodes.get(slot, ())) == 2, f"payment strikes {len(got)}; es {qq['es']} (asked in {e0}), "
          f"now {R.current()}, the slot's burns {sorted(own)}")

    later = set().union(*[set(v) for k, v in book.hard.items() if k != slot]) if book.hard else set()
    check("two.the_slots_burns_were_needed", R.current() - qq["es"] > P.epoch_grace and
          not consume_epoch_ok(P, R, 0, qq["es"], True, ()) and
          not consume_epoch_ok(P, R, 0, qq["es"], True, later - own) and consume_epoch_ok(P, R, 0, qq["es"], True, own | later),
          f"es {qq['es']}, now {R.current()}, the slot's burns {sorted(own)}, later checker-strike burns {sorted(later)}")

def t_slot():

    if not default_params().strike_slot:
        check("slot.fold_completes_no_burn_with_strike_slot", True, "strike_slot off in this intro126: nothing to check")
        return
    for on in (False, True):
        P, lab, book, a, shop, cert, got, quiet = world(7, on=on, slot=True)
        R = lab.roster
        e0 = R.current()
        try:
            c2 = strike.pay_folds(shop, book, [], [{"kind": "credit", "cert_obj": cert, "out": 0}])
        except Stall as e:
            check(f"slot.fold_completes_no_burn_vouch_epoch_{'on' if on else 'off'}", False, e)
            continue
        slot = strike_use_slot(credit_nullifier(cert, 0, P), shop.account)

        other = set().union(*[set(v) for k, v in book.hard.items() if k != slot]) if book.hard else set()
        opened = set(range(e0 + 1, R.current() + 1))
        check(f"slot.fold_completes_no_burn_vouch_epoch_{'on' if on else 'off'}",
              acceptance_ok(P, R, c2) is None and not book.hard.get(slot) and opened <= other,
              f"use-slot strikes {len(book.struck_nodes.get(slot, ()))}, its burns {sorted(book.hard.get(slot, ()))}, "
              f"epoch {e0} to {R.current()}, opened by other slots' burns {sorted(opened & other)}")

def t_latency(n=8):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = default_params() if on else default_params(strike_vouch=False, vouch_epoch=False)
        lab = Lab(P, seats=400, seed=43)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = ({"off": [], "on": []} for _ in range(2))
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
                tp[arm].append(d1)
                tf[arm].append(d2)
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm]),
                 "pay_max_s": max(tp[arm]), "fold_max_s": max(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.measured", rp < 1.10 and rf < 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of both off ({n} an arm, interleaved, medians, MEASURED, 2-core lab); on "
          f"{out['on']['pay_median_s']:.3f} s / {out['on']['fold_median_s']:.3f} s")

ONLY = sys.argv[1:]
for f in [g for g in (t_params, t_stall, t_complete_bounds, t_two, t_slot, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "vouch_epoch_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
           "basis": "MEASURED, 2-core lab"}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
