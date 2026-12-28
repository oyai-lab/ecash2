import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import Params, Refused, acceptance_ok, head_digest, seed_preset, signer_places, sigs_ok, \
    verifier_places
from ecash2.strike import StrikeBook
from strike_verifier_test import world, head, certified, acc, testify, strike_cert_unchecked, sign, cert_for
import gapA_latency as _lat

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results", "seed",
                   "gapA_strike_slot_test.json")
RES, T0 = [], time.time()

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)[:600]})
    print(("PASS " if ok else "FAIL ") + name + ": " + str(detail)[:300], flush=True)

def why(f):
    try:
        f()
        return None
    except Refused as e:
        return e.why

BURNS = []

def _count_burns():
    import ecash2.strike as S
    if getattr(S.burn, "_counted", False):
        return
    keep = S.burn

    def counted(roster, seats, *a, **k):
        BURNS.append(list(seats))
        return keep(roster, seats, *a, **k)
    counted._counted = True
    S.burn = counted

def mk(on):
    _count_burns()
    BURNS.clear()
    P, R, sks, clk = world(distinct_nodes=True, strike_window=60.0, strike_gap=60.0, place_once=True,
                           strike_slot=on)
    book = StrikeBook(P, R, clock=clk)
    R.strike_book = book
    return P, R, sks, clk, book

def shared_checker(P, R):
    ha = head(0)
    va, sa = verifier_places(P, R, ha), set(signer_places(P, R, ha))
    for i in range(1, 400):
        hb = head(i)
        vb, sb = verifier_places(P, R, hb), set(signer_places(P, R, hb))
        both = [s for s in va if s in vb and s not in sa and s not in sb]
        if both:
            return ha, hb, both[0]
    raise SystemExit("no shared seat")

def t_params():
    check("params.off_in_Params", Params().strike_slot is False)
    check("params.on_in_intro126", Params(**seed_preset("intro126")).strike_slot is True)
    check("params.intro126_earlier", Params(**seed_preset("intro126", strike_slot=False)).strike_slot is False)
    try:
        Params(strike_slot=1)
        check("params.non_bool_refused", False)
    except ValueError:
        check("params.non_bool_refused", True)

def cross_checker(on, late_open=False):
    P, R, sks, clk, book = mk(on)
    ha, hb, s = shared_checker(P, R)
    sa, sb = head_digest(ha), head_digest(hb)
    va, vb = verifier_places(P, R, ha), verifier_places(P, R, hb)
    A, B = certified(P, R, sks, ha, "payee-A"), certified(P, R, sks, hb, "payee-B")
    for x in [y for y in va if y != s][:P.u - 1]:
        acc(A, sks, x)
    for x in [y for y in vb if y != s][:P.u - 1]:
        acc(B, sks, x)
    o = {}
    ra = None
    if not late_open:
        ra = book.open_request(s, sa, P.m + va.index(s))
        clk.t += 60
    rb = book.open_request(s, sb, P.m + vb.index(s))
    book.publish_randomness(rb)
    clk.t += 61
    strike_cert_unchecked(book, rb, B, testify(book, sks, rb, 251))
    rB = book.replaced[s]
    acc(B, sks, rB)
    o["B_before"] = acceptance_ok(P, R, B, check_wires=False)
    o["burned_after_B"] = len(BURNS)
    if late_open:
        clk.t += 61
        try:
            ra = book.open_request(s, sa, P.m + va.index(s))
        except Refused as e:
            o["open_A_after_burn"] = e.why
            return o
        o["open_A_after_burn"] = "opened"
        o["second_in_B"] = why(lambda: book.open_request(s, sb, P.m + vb.index(s))) if True else None
    book.publish_randomness(ra)
    clk.t += 61
    o["strike_A"] = why(lambda: strike_cert_unchecked(book, ra, A, testify(book, sks, ra, 251))) or "struck"
    rA = book.rep(sa, s)
    o["rA"], o["rB"] = rA, rB
    o["rec_B"] = book.rep(sb, s)
    o["burned_after_A"] = len(BURNS)
    o["B_after"] = acceptance_ok(P, R, B, check_wires=False)
    o["rB_may_sign_B"] = why(lambda: book.may_replace_sign(s, rB, sb, B.digest())) or "yes"
    o["rA_may_sign_B"] = why(lambda: book.may_replace_sign(s, rA, sb, B.digest())) or "yes"
    if rA is not None and rA not in set(va) | set(signer_places(P, R, ha)):
        acc(A, sks, rA)
        o["A_with_rA"] = acceptance_ok(P, R, A, check_wires=False)
    return o

def t_checker():
    o = cross_checker(False)
    check("checker.off_reproduces_model66", o["strike_A"] == "struck" and o["B_before"] is None and
          o["B_after"] is not None and o["rB_may_sign_B"] != "yes", o)
    o = cross_checker(True)
    check("checker.on_struck_in_both", o["strike_A"] == "struck", o["strike_A"])
    check("checker.on_record_per_slot", o["rec_B"] == o["rB"] and o["rA"] is not None, (o["rA"], o["rB"], o["rec_B"]))
    check("checker.on_B_keeps_passing", o["B_before"] is None and o["B_after"] is None, (o["B_before"], o["B_after"]))
    check("checker.on_rB_signs_B_only", o["rB_may_sign_B"] == "yes" and o["rA_may_sign_B"] != "yes",
          (o["rB_may_sign_B"], o["rA_may_sign_B"]))
    check("checker.on_A_completes_with_rA", o.get("A_with_rA", "rA holds a place") is None, o.get("A_with_rA"))
    check("checker.on_burns_once", o["burned_after_A"] == o["burned_after_B"], (o["burned_after_B"], o["burned_after_A"]))

def cross_signer(on):
    P, R, sks, clk, book = mk(on)
    ha = head(0)
    pa, va = signer_places(P, R, ha), set(verifier_places(P, R, ha))
    for i in range(1, 400):
        hb = head(i)
        pb, vb = signer_places(P, R, hb), set(verifier_places(P, R, hb))
        both = [x for x in pa if x in pb and x not in va and x not in vb]
        if both:
            break
    s = both[0]
    A, B = cert_for(P, R, ha, "payee-A"), cert_for(P, R, hb, "payee-B")
    for x in [y for y in pa if y != s][:P.n - 1]:
        sign(A, sks, x)
    for x in [y for y in pb if y != s][:P.n - 1]:
        sign(B, sks, x)
    ra = book.open_request(s, head_digest(ha), pa.index(s))
    clk.t += 60
    rb = book.open_request(s, head_digest(hb), pb.index(s))
    book.publish_randomness(rb)
    clk.t += 61
    book.strike_head(rb, hb, B.digest(), testify(book, sks, rb, 251))
    rB = book.replaced[s]
    sign(B, sks, rB)
    o = {"B_before": sigs_ok(P, R, B)}
    book.publish_randomness(ra)
    clk.t += 1
    o["strike_A"] = why(lambda: book.strike_head(ra, ha, A.digest(), testify(book, sks, ra, 251))) or "struck"
    o["B_after"] = sigs_ok(P, R, B)
    rA = book.rep(head_digest(ha), s)
    if rA is not None and rA not in set(pa) | va:
        sign(A, sks, rA)
        o["A_with_rA"] = sigs_ok(P, R, A)
    return o

def t_signer():
    o = cross_signer(False)
    check("signer.off_reproduces_model66", o["B_before"] is None and o["B_after"] is not None, o)
    o = cross_signer(True)
    check("signer.on_B_keeps_passing", o["strike_A"] == "struck" and o["B_before"] is None and o["B_after"] is None, o)
    check("signer.on_A_completes_with_rA", o.get("A_with_rA", "rA holds a place") is None, o.get("A_with_rA"))

def t_after():
    o = cross_checker(False, late_open=True)
    check("after.off_refused", o["open_A_after_burn"] == "strike: node already burned", o["open_A_after_burn"])
    o = cross_checker(True, late_open=True)
    check("after.on_admitted", o["open_A_after_burn"] == "opened", o["open_A_after_burn"])
    check("after.on_second_in_same_slot_refused", o.get("second_in_B") == "strike: already struck in this slot",
          o.get("second_in_B"))
    check("after.on_struck_no_second_burn", o.get("strike_A") == "struck" and o["burned_after_A"] == o["burned_after_B"],
          (o.get("strike_A"), o["burned_after_B"], o["burned_after_A"]))
    check("after.on_B_keeps_passing", o["B_after"] is None, o["B_after"])
    check("after.on_A_completes", o.get("A_with_rA", "rA holds a place") is None, o.get("A_with_rA"))

TIMES = {}

def t_latency(n=int(os.environ.get("N_ARM", "16"))):

    import statistics
    from ecash2.core import Lab, default_params
    ar = {}
    for arm, kw in (("off", dict(strike_slot=False)), ("on", dict(strike_slot=True))):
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

for f in (t_params, t_checker, t_signer, t_after, t_latency):
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "gapA_strike_slot_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
           "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1, default=str)
sys.exit(0 if passed == len(RES) else 1)
