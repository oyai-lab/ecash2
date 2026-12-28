import json
import random
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, signer_places
from ecash2.desk import Desk
from ecash2.exchange import default_counter
from ecash2.fxlimit import LimitBoard, burn_overlimit, conversion_msg

USD, EUR = 0, 1
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "desk_limits_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def lab_for(**kw):
    P = Params(n=5, m=7, v=5, u=4, funded_counter=True, **kw)
    lab = Lab(P, seats=40, seed=7, stake=200_000_000)
    return lab, lab.open_account("alice", 50_000_000), lab.open_account("emile", 0, cur="EUR")

def main():
    t0 = time.time()

    lab, a, e = lab_for(counter_limits=True)
    d = Desk(lab)
    b = d.counter.limits
    check("on.board_of_the_epoch", b is not None and len(b.nodes) == 40 and (b.signers, b.jury) == (5, 7)
          and b.epoch == lab.roster.current(), (None if b is None else (len(b.nodes), b.signers, b.jury, b.epoch)))
    labo, _, _ = lab_for()
    check("off.no_board", Desk(labo).counter.limits is None)
    try:
        Params(n=5, m=7, v=5, u=4, counter_limits=True)
        check("needs_funded_counter", False, "taken")
    except ValueError as x:
        check("needs_funded_counter", "funded_counter" in str(x), x)

    jury = signer_places(lab.P, lab.roster, a.head)
    pos0 = list(d.counter.ccap.pos["counter"])
    leg_in, leg_out, got = d.pay_across(a, "USD", e.account, "EUR", 1_500_000)
    cid, sigs = d.counter.last_sigs
    check("instant_signed_by_payers_jury", leg_out is not None and got > 0 and len(sigs) == 5
          and set(sigs) <= set(jury[:7]), (got, sorted(sigs), jury[:7]))
    check("breaker_took_it_first", d.counter.ccap.pos["counter"] != pos0, d.counter.ccap.pos["counter"])
    logged = all(any(x[0] == cid for x in b.evidence(n)) for n in sigs)
    check("each_signature_logged_as_evidence", logged)

    labt, at, et = lab_for(counter_limits=True, counter_cap_usd=8)
    dt = Desk(labt)
    _, lo1, g1 = dt.pay_across(at, "USD", et.account, "EUR", 900_000)
    pos1 = list(dt.counter.ccap.pos["counter"])
    _, lo2, g2 = dt.pay_across(at, "USD", et.account, "EUR", 1_100_000)

    check("within_limit_instant", lo1 is not None and g1 > 0, g1)
    check("past_limit_waits_for_auction", lo2 is None and g2 == 0 and len(dt.waiting) == 1, (g2, len(dt.waiting)))
    check("past_limit_breaker_part_back", dt.counter.ccap.pos["counter"] == pos1,
          (pos1, dt.counter.ccap.pos["counter"]))
    r0 = dt.counter.limits.round
    dt.counter.funds.bal["eu"] = [0, 100 * 10**6, 0]
    dt.counter.book.commit("eu", EUR, USD, 800_000)
    p, outs = dt.auction()
    check("auction_pays_the_waiting_one", len(outs) == 1 and outs[0][2] > 0, outs[0][2] if outs else None)
    check("new_round_resets_counts", dt.counter.limits.round == r0 + 1)
    _, lo3, g3 = dt.pay_across(at, "USD", et.account, "EUR", 900_000)
    check("after_new_round_instant_again", lo3 is not None and g3 > 0, g3)

    c2 = default_counter(node_limits=LimitBoard.from_lab(labt, 8, signers=5, jury=7))
    j7 = signer_places(labt.P, labt.roster, at.head)[:7]
    o1, t1 = c2.quote(USD, EUR, 900_000, None, j7)
    p1 = list(c2.ccap.pos["counter"])
    o2, t2 = c2.quote(USD, EUR, 900_000, None, j7)
    check("same_jury_count_binds", o1 and o2 is None and c2.ccap.pos["counter"] == p1, (o1, o2, p1))
    c2.cancel(t1)
    check("cancel_returns_breaker_keeps_signatures", c2.ccap.pos["counter"] == [0, 0, 0] and
          all(c2.limits.nodes[n].used[USD] == 900_000 for n in c2.last_sigs[1]), c2.ccap.pos["counter"])

    rng = random.Random(4126)
    c3 = default_counter(node_limits=LimitBoard.from_lab(labt, 8, signers=5, jury=7), allowance_usd=10_000.0)
    seats = sorted(c3.limits.nodes)
    took = 0
    for _ in range(400):
        amt = rng.randint(10_000, 400_000)
        o, _ = c3.quote(USD, EUR, amt, None, rng.sample(seats, 7))
        if o:
            took += amt
    check("fresh_juries_total_within_cap", 0 < took <= 8_000_000,
          f"instant total ${took / 1e6:.2f} of the $8 cap in one round (bound: 40 seats x $1 / 5 signers)")

    lim = dt.counter.limits
    n0 = sorted(dt.counter.last_sigs[1])[0]
    ev = lim.evidence(n0)
    honest = burn_overlimit(labt.roster, lim.cert, lim.auction.vks, n0, ev, epoch=lim.epoch)
    check("within_limit_no_burn", honest is None and len(ev) >= 1, len(ev))
    sk = lim.nodes[n0].sk
    extra = 2 * lim.cert.limits[n0][USD]
    sig = sk.sign(conversion_msg(lim.cert.round, n0, "rogue", USD, EUR, extra)).signature
    rec = burn_overlimit(labt.roster, lim.cert, lim.auction.vks, n0, ev + [("rogue", USD, EUR, extra, sig)],
                         epoch=lim.epoch)
    check("past_limit_signature_burns", rec is not None, rec)

    def times(limits, k=60):
        out = []
        for _ in range(k):
            c = default_counter(node_limits=LimitBoard.from_lab(lab, 10_000, signers=5, jury=7) if limits else None)
            t = time.perf_counter()
            c.quote(USD, EUR, 1_000_000, None, jury[:7] if limits else None)
            out.append((time.perf_counter() - t) * 1000)
        return out
    on, off = times(True), times(False)
    mon, moff = statistics.median(on), statistics.median(off)
    check("timing_recorded", mon > 0 and moff > 0,
          f"quote median {mon:.3f} ms with limits, {moff:.3f} ms without ({mon / moff:.1f}x); one conversion signs 5 "
          f"Ed25519 signatures; not on the payment or fold path")
    passed = sum(x["pass"] for x in RES)
    print(f"{passed} of {len(RES)} PASS in {time.time() - t0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"passed": passed, "of": len(RES), "checks": RES, "quote_ms": {"limits": on, "none": off},
                   "basis": "MEASURED, 2-core lab; lab figures ASSUMED (stakes $200 a seat, cap $8 and $10,000)"}, f,
                  indent=1)
    return passed == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
