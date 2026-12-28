import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import Params, Refused, acceptance_ok, head_digest, seed_preset, verifier_places
from ecash2.strike import StrikeBook
from strike_verifier_test import world, head, certified, acc, testify, strike_cert_unchecked
import gapA_latency as _lat

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results", "seed",
                   "gapA_strike_once_test.json")
RES, TIMES, T0 = [], {}, time.time()
BURNS = []

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)[:600]})
    print(("PASS " if ok else "FAIL ") + name + ": " + str(detail)[:300], flush=True)

def why(f):
    try:
        f()
        return None
    except Refused as e:
        return e.why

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

def mk(once):
    _count_burns()
    BURNS.clear()
    P, R, sks, clk = world(distinct_nodes=True, strike_window=60.0, strike_gap=60.0, place_once=True,
                           strike_slot=True, strike_once=once)
    book = StrikeBook(P, R, clock=clk)
    R.strike_book = book
    return P, R, sks, clk, book

def setup(P, R, sks, i=0):
    h = head(i)
    vb = verifier_places(P, R, h)
    B = certified(P, R, sks, h, "payee-B")
    s = vb[0]
    for x in [y for y in vb if y != s][:P.u - 1]:
        acc(B, sks, x)
    return h, vb, head_digest(h), B, s

def t_params():
    check("params.off_in_Params", Params().strike_once is False)
    check("params.on_in_intro126", Params(**seed_preset("intro126")).strike_once is True)
    check("params.intro126_earlier", Params(**seed_preset("intro126", strike_once=False)).strike_once is False)
    try:
        Params(strike_once=1)
        check("params.non_bool_refused", False)
    except ValueError:
        check("params.non_bool_refused", True)
    check("params.inert_without_strike", Params(**seed_preset("intro126", strike=False, seed_strike=False)).strike_once is True)

def q1(once):

    P, R, sks, clk, book = mk(once)
    h, vb, sl, B, s = setup(P, R, sks)
    pl = P.m + vb.index(s)
    r1 = book.open_request(s, sl, pl)
    clk.t += 60
    r2, w2 = None, None
    try:
        r2 = book.open_request(s, sl, pl)
    except Refused as e:
        w2 = e.why
    book.publish_randomness(r1)
    if r2 is not None:
        book.publish_randomness(r2)
    clk.t += 61
    strike_cert_unchecked(book, r1, B, testify(book, sks, r1, 251))
    rep1 = book.rep(sl, s)
    acc(B, sks, rep1)
    ok1 = acceptance_ok(P, R, B, check_wires=False)
    o = {"open_2": w2 or "opened", "B_after_1": ok1, "burns_after_1": len(BURNS)}
    if r2 is not None:
        clk.t += 61
        o["strike_2"] = why(lambda: strike_cert_unchecked(book, r2, B, testimony=testify(book, sks, r2, 251))) or "struck"
        o["rec_moved"] = book.rep(sl, s) != rep1
    o["B_end"] = acceptance_ok(P, R, B, check_wires=False)
    o["burns"] = len(BURNS)
    return o

def t_q1():
    off = q1(False)
    check("q1.off_reproduces_model_67", off["open_2"] == "opened" and off.get("strike_2") == "struck"
          and off.get("rec_moved") and off["B_after_1"] is None and off["B_end"] is not None, off)
    on = q1(True)
    check("q1.on_second_request_refused", on["open_2"] is not None and "(once)" in str(on["open_2"]), on["open_2"])
    check("q1.on_B_keeps_passing", on["B_after_1"] is None and on["B_end"] is None, on)
    check("q1.on_one_burn", on["burns"] == 1, on["burns"])

def t_race():

    P, R, sks, clk, book = mk(True)
    h, vb, sl, B, s = setup(P, R, sks)
    pl = P.m + vb.index(s)
    r1 = book.open_request(s, sl, pl)
    clk.t += P.strike_window + P.strike_gap + 1
    w = why(lambda: book.open_request(s, sl, pl))
    check("race.abandoned_request_does_not_hold_seat", w is None, w)
    r2 = [k for k, q in book.requests.items() if q["node"] == s and k != r1][0]
    book.publish_randomness(r1)
    book.publish_randomness(r2)
    clk.t += 61
    strike_cert_unchecked(book, r1, B, testify(book, sks, r1, 251))
    rep1 = book.rep(sl, s)
    acc(B, sks, rep1)
    w2 = why(lambda: strike_cert_unchecked(book, r2, B, testimony=testify(book, sks, r2, 251)))
    check("race.second_strike_refused", w2 is not None and "(once)" in w2, w2)
    check("race.record_kept", book.rep(sl, s) == rep1, book.rep(sl, s))
    check("race.B_keeps_passing", acceptance_ok(P, R, B, check_wires=False) is None)
    check("race.one_burn", len(BURNS) == 1, len(BURNS))
    w3 = why(lambda: book.open_request(s, sl, pl))
    check("race.after_strike_refused", w3 is not None, w3)

def t_other():

    P, R, sks, clk, book = mk(True)
    h, vb, sl, B, s = setup(P, R, sks)
    book.open_request(s, sl, P.m + vb.index(s))
    clk.t += P.strike_gap
    other = head_digest(head(7))
    w = why(lambda: book.open_request(s, other, P.m))
    check("other.not_held_by_once", w is None or "(once)" not in w, w)

def t_voided():

    P, R, sks, clk, book = mk(True)
    h, vb, sl, B, s = setup(P, R, sks)
    pl = P.m + vb.index(s)
    r1 = book.open_request(s, sl, pl)
    with book.lock:
        book._do("void", {"req": r1.hex()})
    clk.t += P.strike_gap
    w = why(lambda: book.open_request(s, sl, pl))
    check("voided.new_request_opens", w is None, w)

def t_latency(n=int(os.environ.get("N_ARM", "16"))):

    import statistics
    from ecash2.core import Lab, default_params
    ar = {}
    for arm, kw in (("off", dict(strike_once=False)), ("on", dict(strike_once=True))):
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

fs = [t_params, t_q1, t_race, t_other, t_voided] + ([] if os.environ.get("NO_LATENCY") else [t_latency])
for f in fs:
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"test": "gapA_strike_once_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
           "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1, default=str)
sys.exit(0 if passed == len(RES) else 1)
