import copy
import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import zk
from ecash2.complaint import SignedRecord, adjudicate
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import AuctionRecord, default_counter

D = 10**6
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "complaint_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def run(on=True, seed=5, n=20, bad_box=(), record_check=True):
    r = random.Random(seed)
    who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(n)}
    c = default_counter({w: list(v) for w, v in who.items()}, record_check=record_check, complaints=on)
    bids = []
    for k, w in enumerate(who):
        si = r.randrange(3)
        ti = (si + r.randrange(1, 3)) % 3
        lim = None if k % 3 else None
        cm, o = c.book.commit(w, si, ti, r.randrange(1, 2_000) * (D if si != 2 else 1_000), lim)
        if k in bad_box:
            g = bytes(c.book.sealed[cm])
            c.book.sealed[cm] = g[:zk.PT] + b"\x00" * (len(g) - zk.PT)
        rs = c.receipt(cm) if on else None
        bids.append((cm, o, bytes(c.book.sealed[cm]), rs))
    c.funds.bal.setdefault("desk:p", [0, 0, 0])[0] += 50 * D
    c.queue("desk:p", 0, 1, 50 * D)
    t1 = time.perf_counter()
    c.auction()
    return c, bids, time.perf_counter() - t1

def resign(c, sr):
    sr.sig = c.committee.sign(sr.msg())
    return sr

def judge(c, bid, sr):
    cm, o, box, rs = bid
    return adjudicate(o, cm, box, rs, sr, c.committee.vk, c.akey.Y, c.akey.t)

def main():
    t0 = time.time()
    check("off_in_Params", Params().auction_complaints is False)
    check("off_in_intro126", default_params().auction_complaints is False)
    check("needs_record_check", refused(funded_counter=True, auction_complaints=True) is not None)
    check("takes_with_intro126", Params(**seed_preset("intro126", auction_complaints=True)).auction_complaints)
    from ecash2.desk import Desk
    lab = Lab(Params(**seed_preset("intro126", auction_complaints=True, counter_hidden=False)), seats=300, seed=3,
              stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.complaints is True)
    try:
        run(record_check=False)
        check("counter_needs_record_check", False)
    except ValueError as e:
        check("counter_needs_record_check", True, e)

    c, bids, _ = run(bad_box=(4,))
    sr = c.last.signed
    check("signed.record_and_failure_published", sr is not None and dict(sr.failed).keys() == {bids[4][0]}
          and len(sr.shares[bids[4][0]]) == c.akey.t, dict(failed=len(sr.failed)))
    vs = [judge(c, b, sr) for b in bids]
    check("honest.every_complaint_refused", not any(v.upheld for v in vs), [v.why for v in vs][:2] + [vs[4].why])
    check("honest.bad_box_shown_by_shares", "does not open to this order" in vs[4].why, vs[4].why)

    g = bids[1]
    rec = c.last.signed.record
    keep = [k for k, x in enumerate(rec.bids) if x[0] != g[0]]
    from ecash2.helpopen import helper_open
    from ecash2.exchange import clear, fills, settle
    import numpy as np
    bids2 = tuple(rec.bids[k] for k in keep)
    s = np.array([x[2] for x in bids2], int)
    t = np.array([x[3] for x in bids2], int)
    a = np.array([x[4] for x in bids2], np.int64)
    L = np.array([np.nan if x[5] is None else x[5] for x in bids2], float)
    b = np.array([x[1] for x in bids2])
    p, _, ex = clear(s, t, a, L, ref=np.array(rec.ref, float)) if rec.clearing == "plain" else (None, None, None)
    if rec.clearing == "sum":
        from ecash2.sumclear import clear_sum
        p, _, ex = clear_sum(s, t, a, L, ref=np.array(rec.ref, float))
    from ecash2.exchange import cut_back
    if rec.cut is not None:
        a = np.array(cut_back(b, s, t, a, L, p, ex), np.int64)
    nets, cnt = settle(b, s, t, a, p, ex)
    bought = fills(s, t, a, p, ex)[1].tolist()
    lie = AuctionRecord(rec.ref, bids2, tuple(float(x) for x in p), tuple(int(x) for x in bought),
                        {str(w): [int(x) for x in v] for w, v in nets.items()}, tuple(int(x) for x in cnt),
                        rec.clearing, None if rec.cut is None else tuple(int(x) for x in a))
    parts, _ = helper_open(c.akey, g[2])
    sr2 = resign(c, SignedRecord(sr.ctx, lie, tuple(sr.failed) + ((g[0], "sealed opening does not decrypt"),),
                                 dict(sr.shares, **{g[0]: parts})))
    v = judge(c, g, sr2)
    kinds = [d[0] for d in v.diffs]
    check("upheld.good_bid_failed", v.upheld and "disposition" in kinds and v.signers, dict(why=v.why, diffs=kinds))
    check("upheld.lists_rates_residual_boundary", any(k in kinds for k in ("rates", "residual", "boundary_total")),
          kinds)
    sr3 = resign(c, SignedRecord(sr.ctx, lie, tuple(sr.failed) + ((g[0], "sealed opening does not decrypt"),),
                                 dict(sr.shares)))
    check("upheld.failure_without_shares", judge(c, g, sr3).upheld and "no valid decryption shares"
          in judge(c, g, sr3).why)
    sr4 = resign(c, SignedRecord(sr.ctx, lie, tuple(sr.failed), dict(sr.shares)))
    check("upheld.receipted_order_missing", judge(c, g, sr4).upheld and "missing" in judge(c, g, sr4).why)
    k1 = next(k for k, x in enumerate(rec.bids) if x[0] == g[0])
    wrong = list(rec.bids)
    x = wrong[k1]
    wrong[k1] = (x[0], x[1], x[2], x[3], x[4] + 1, x[5])
    sr5 = resign(c, SignedRecord(sr.ctx, AuctionRecord(rec.ref, tuple(wrong), rec.prices, rec.bought, rec.nets,
                                                       rec.counter, rec.clearing, rec.cut), sr.failed, sr.shares))
    v5 = judge(c, g, sr5)
    check("upheld.order_stated_otherwise_or_not_recomputing", v5.upheld, v5.why)

    cm, o, box, rs = g
    check("refused.forged_receipt", not adjudicate(o, cm, box, bytes(64), sr2, c.committee.vk, c.akey.Y,
                                                   c.akey.t).upheld)
    from ecash2.complaint import receipt_msg
    other_rs = c.committee.sign(receipt_msg("auction round 1", cm, box))
    check("refused.receipt_of_another_round", not adjudicate(o, cm, box, other_rs, sr2, c.committee.vk, c.akey.Y,
                                                             c.akey.t).upheld)
    unsigned = copy.copy(sr2)
    unsigned.sig = bytes(64)
    check("refused.record_not_signed", not judge(c, g, unsigned).upheld)
    check("refused.opening_not_the_commitment",
          not adjudicate((o[0], o[1], o[2], o[3] + 1, o[4], o[5]), cm, box, rs, sr2, c.committee.vk, c.akey.Y,
                         c.akey.t).upheld)
    bb = bids[4]
    check("refused.bad_box_with_true_opening", not judge(c, bb, sr).upheld and "does not open" in judge(c, bb, sr).why)
    later = run(seed=7)[0]
    check("round.context_moves", later.round_no == 1 and c.ctx() != sr.ctx, c.ctx())

    times = {False: [], True: []}
    for r in range(6):
        for on in ((False, True) if r % 2 == 0 else (True, False)):
            times[on].append(run(on, seed=4000 + r, n=40)[2])
    o0, o1 = statistics.median(times[False]), statistics.median(times[True])
    tj = []
    for _ in range(5):
        t1 = time.perf_counter()
        judge(c, g, sr2)
        tj.append(time.perf_counter() - t1)
    check("timing.measured", True, dict(auction_ms_off=round(o0 * 1e3, 1), auction_ms_on=round(o1 * 1e3, 1),
                                        ratio=round(o1 / o0, 3), judge_ms=round(statistics.median(tj) * 1e3, 1),
                                        rounds=6, bids=41))
    TIMING.update(auction_ms_off=o0 * 1e3, auction_ms_on=o1 * 1e3, ratio=o1 / o0,
                  judge_ms=statistics.median(tj) * 1e3)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_complaint_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
