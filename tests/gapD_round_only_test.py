import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.desk import Desk

USD, EUR = 0, 1
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "round_only_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def lab_for(**kw):
    P = Params(n=5, m=7, v=5, u=4, funded_counter=True, counter_limits=True, **kw)
    lab = Lab(P, seats=40, seed=7, stake=200_000_000)
    return lab, lab.open_account("alice", 50_000_000), lab.open_account("emile", 0, cur="EUR")

def stale_pay(d, a, e, amount):

    orig = a.pay

    def pay_and_tick(*x, **k):
        r = orig(*x, **k)
        with d.counter.lock:
            d.counter.limits.new_round([round(float(v) * 10**18) for v in d.counter.posted])
        return r
    a.pay = pay_and_tick
    try:
        return d.pay_across(a, "USD", e.account, "EUR", amount)
    finally:
        a.pay = orig

def main():
    t0 = time.time()
    check("off_in_Params", Params().counter_round_only is False)
    check("on_in_intro126", default_params().counter_round_only is True)
    check("earlier_intro126", Params(**seed_preset("intro126", counter_round_only=False)).counter_round_only is False)
    check("needs_counter_limits", refused(funded_counter=True, counter_round_only=True) is not None,
          refused(funded_counter=True, counter_round_only=True))
    check("bool_only", refused(funded_counter=True, counter_limits=True, counter_round_only=1) is not None)
    lab, a, e = lab_for(counter_round_only=True)
    d = Desk(lab)
    check("desk_counter_takes_it", d.counter.round_only is True)
    lab0, a0, e0 = lab_for()
    d0 = Desk(lab0)
    check("desk_counter_off", d0.counter.round_only is False)

    _, lo, got = d.pay_across(a, "USD", e.account, "EUR", 900_000)
    check("same.own_round_instant", lo is not None and got > 0, got)

    pos = list(d.counter.ccap.pos["counter"])
    _, lo, got = stale_pay(d, a, e, 900_000)
    check("stale.on_waits_for_auction", lo is None and got == 0 and len(d.waiting) == 1, (got, len(d.waiting)))
    check("stale.on_breaker_part_back", d.counter.ccap.pos["counter"] == pos, (pos, d.counter.ccap.pos["counter"]))
    d.counter.funds.bal["eu"] = [0, 100 * 10**6, 0]
    d.counter.book.commit("eu", EUR, USD, 800_000)
    _, outs = d.auction()
    check("stale.on_next_auction_pays", len(outs) == 1 and outs[0][2] > 0 and not d.waiting,
          outs[0][2] if outs else None)
    _, lo, got = stale_pay(d0, a0, e0, 900_000)
    check("stale.off_taken_at_old_signatures", lo is not None and got > 0, got)

    took = {}
    for on in (False, True):
        labb, ab, eb = lab_for(counter_cap_usd=8, counter_round_only=on)
        db = Desk(labb)
        r_taken = {}
        for k in range(4):
            r_before = db.counter.limits.round
            _, lo, got = stale_pay(db, ab, eb, 900_000) if k % 2 == 0 else \
                db.pay_across(ab, "USD", eb.account, "EUR", 900_000)
            if lo is not None:
                r_taken.setdefault(db.counter.limits.round, []).append(r_before)
        took[on] = sum(1 for r, src in r_taken.items() for s in src if s != r)
    check("bound.no_conversion_taken_on_an_earlier_rounds_signatures", took[True] == 0 and took[False] > 0, took)

    times = {False: [], True: []}
    desks = {}
    for on in (False, True):
        lt, at, et = lab_for(counter_round_only=on)
        desks[on] = (Desk(lt), at, et)
    for r in range(6):
        for on in ((False, True) if r % 2 == 0 else (True, False)):
            dd, at, et = desks[on]
            t1 = time.perf_counter()
            dd.pay_across(at, "USD", et.account, "EUR", 300_000)
            times[on].append(time.perf_counter() - t1)
            with dd.counter.lock:
                dd.counter.limits.new_round([round(float(v) * 10**18) for v in dd.counter.posted])
    off, on_ = statistics.median(times[False]), statistics.median(times[True])
    check("timing.measured", True, dict(pay_ms_off=round(off * 1e3, 1), pay_ms_on=round(on_ * 1e3, 1),
                                        ratio=round(on_ / off, 3), each_arm=6))
    TIMING.update(pay_ms_off=off * 1e3, pay_ms_on=on_ * 1e3, ratio=on_ / off)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_round_only_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
