import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import zk
from ecash2.auctionkey import AuctionShort, ThresholdAuctionKey
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import AuctionKey, Book, Funds, default_counter
from ecash2.helpopen import SHORT, check_open, helper_open, open_helped

D = 10**6
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "open_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def book(key, n=12, seed=1, bad_box=()):

    r = random.Random(seed)
    f = Funds({f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(n)}, penalty=0.01, net_release=True, min_fine=1)
    bk = Book(funds=f, auction_pk=key.pk)
    cs = []
    for i in range(n):
        si = r.randrange(3)
        ti = (si + r.randrange(1, 3)) % 3
        c, _ = bk.commit(f"b{i}", si, ti, r.randrange(1, 2_000) * (D if si != 2 else 1_000), None)
        if i in bad_box:
            good = bytes(bk.sealed[c])
            bk.sealed[c] = good[:zk.PT] + b"\x00" * (len(good) - zk.PT)
        cs.append(c)
    bk.close()
    return bk, f, cs

def outcome(bk, f, why):
    fined = bk.penalize_unopened()
    return (sorted(map(tuple, bk.opened)), sorted(c for c, _ in why), sorted(fined), list(f.burned))

def main():
    t0 = time.time()
    check("off_in_Params", Params().auction_helper_open is False)
    check("on_in_intro126", default_params().auction_helper_open is True)
    check("needs_funded_counter", refused(auction_helper_open=True) is not None)
    check("bool_only", refused(**seed_preset("intro126", auction_helper_open=1)) is not None)
    from ecash2.desk import Desk
    lab = Lab(Params(**seed_preset("intro126", counter_hidden=False)), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.helper_open is True)
    try:
        default_counter(key=AuctionKey(), helper_open=True)
        check("needs_threshold_key", False)
    except ValueError as e:
        check("needs_threshold_key", True, e)

    key = ThresholdAuctionKey(7, 5)
    same = True
    for seed in range(3):
        ref = book(key, seed=seed, bad_box=(3,))
        hlp = book(key, seed=seed, bad_box=(3,))

        a = outcome(ref[0], ref[1], ref[0].open_sealed(key))
        w = hlp[0].open_sealed(key, helped=True)
        b = outcome(hlp[0], hlp[1], w)
        same &= a[0] == b[0] and len(a[1]) == len(b[1]) == 1 and a[3] == b[3]
        same &= hlp[0].open_report.redone == [] and hlp[0].open_report.wrong == []
    check("same.honest_helpers_as_consensus", same)

    def other_opening(key, c, box, res):
        parts, o = res
        return parts, (o[0], o[1], o[2], o[3] + 1, *o[4:])

    def claim_bad(key, c, box, res):
        return res[0], None

    def forged(key, c, box, res):
        parts = dict(res[0])
        i = next(iter(parts))
        p = parts[i]
        parts[i] = (zk.pt_bytes(zk.pt(p[0]) + zk.G), *p[1:])
        return parts, res[1]

    def short(key, c, box, res):
        parts = dict(res[0])
        parts.pop(next(iter(parts)))
        return parts, res[1]

    def twice(key, c, box, res):
        parts = dict(res[0])
        ks = list(parts)
        parts[ks[1]] = parts[ks[0]]
        return parts, res[1]

    def garbage(key, c, box, res):
        return "nonsense"

    stolen = {}

    def swap(key, c, box, res):
        return stolen.get("res", res)

    for name, lie in (("other_opening", other_opening), ("claim_bad", claim_bad), ("forged_partial", forged),
                      ("short_partials", short), ("same_node_twice", twice), ("garbage", garbage),
                      ("another_box", swap)):
        bk, f, cs = book(key, seed=7)
        ref = book(key, seed=7)
        if name == "another_box":
            stolen["res"] = helper_open(key, bk.sealed[cs[1]])
        a = outcome(ref[0], ref[1], ref[0].open_sealed(key))
        w = bk.open_sealed(key, helped=True, bad_helpers={0: lie})
        b = outcome(bk, f, w)
        rep = bk.open_report
        check(f"lies.{name}_refused_named", a[0] == b[0] and a[2] == b[2] == [] and rep.wrong
              and rep.wrong[0][0] == 0 and rep.redone == [], dict(wrong=rep.wrong, redone=len(rep.redone)))

    bk, f, cs = book(key, seed=8)
    w = bk.open_sealed(key, helped=True, bad_helpers={0: claim_bad, 1: other_opening})
    b = outcome(bk, f, w)
    check("lies.both_copies_consensus_opens", len(b[0]) == 12 and b[2] == []
          and bk.open_report.redone == [cs[0], cs[8]]
          and [h for h, _ in bk.open_report.wrong] == [0, 1, 0, 1], bk.open_report.redone)

    r = random.Random(9)
    f2 = Funds({f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(12)}, penalty=0.01, net_release=True, min_fine=1)
    bk2 = Book(funds=f2, auction_pk=key.pk)
    si = r.randrange(3)
    ti = (si + r.randrange(1, 3)) % 3
    c0, o0 = bk2.commit("b0", si, ti, r.randrange(1, 2_000) * (D if si != 2 else 1_000), None)
    good = bytes(bk2.sealed[c0])
    bk2.sealed[c0] = good[:zk.PT] + b"\x00" * (len(good) - zk.PT)
    bk2.close()

    def friendly(key, c, box, res):
        return res[0], tuple(o0)
    w = bk2.open_sealed(key, helped=True, bad_helpers={0: friendly})
    fined = bk2.penalize_unopened()
    check("collude.bad_box_true_opening_refused_fined", fined == [c0] and f2.burned[si] > 0 and bk2.opened == []
          and bk2.open_report.wrong != [], dict(fined=len(fined), burned=f2.burned,
                                                               wrong=bk2.open_report.wrong))

    bk, f, cs = book(key, seed=10, bad_box=(2, 5))
    b = outcome(bk, f, bk.open_sealed(key, helped=True))
    check("bad_box.fined_on_proven_result", sorted(b[2]) == sorted([cs[2], cs[5]]) and bk.open_report.redone == []
          and bk.open_report.wrong == [], dict(fined=len(b[2])))
    res = helper_open(key, bk.sealed[cs[2]])
    check("bad_box.check_takes_proven_none", res[1] is None and check_open(key, bk.sealed[cs[2]], res))

    k2 = ThresholdAuctionKey(7, 5)
    bk, f, cs = book(k2, seed=11)
    k2.silent = {1, 2, 3}
    try:
        bk.open_sealed(k2, helped=True)
        check("short.auction_waits", False)
    except AuctionShort as e:
        check("short.auction_waits", bk.opened == [], e)
    bk, f, cs = book(k2, seed=11)
    try:
        bk.open_sealed(k2, helped=True)
    except AuctionShort:
        pass
    check("short.nothing_judged", bk.opened == [] and f.burned == [0, 0, 0])
    k2.silent = {1}
    w = bk.open_sealed(k2, helped=True)
    check("short.opens_when_nodes_return", len(bk.opened) == 12 and w == [], len(bk.opened))
    check("short.helper_result_short_not_taken", helper_open(ThresholdAuctionKey(3, 3), b"\x00")[1] is None
          and not check_open(key, bk.sealed[cs[0]], ({}, SHORT)))

    def run(on, seed=5, n=30, key=None):
        r = random.Random(seed)
        who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(n)}
        c = default_counter({w: list(v) for w, v in who.items()}, helper_open=on, key=key)
        for w in who:
            si = r.randrange(3)
            ti = (si + r.randrange(1, 3)) % 3
            c.book.commit(w, si, ti, r.randrange(1, 2_000) * (D if si != 2 else 1_000), None)
        c.funds.bal.setdefault("desk:p", [0, 0, 0])[0] += 50 * D
        c.queue("desk:p", 0, 1, 50 * D)
        c.quote(0, 1, 600 * D)
        t1 = time.perf_counter()
        c.auction()
        dt = time.perf_counter() - t1
        return c, dt, (c.open_reports[-1].helper_s if on else 0.0)

    a, *_ = run(False)
    b, *_ = run(True)
    check("counter.same_as_off", a.last.nets == b.last.nets and list(a.posted) == list(b.posted)
          and a.last.fined == b.last.fined and a.funds.bal == b.funds.bal and len(b.open_reports) == 1
          and b.open_reports[0].wrong == [], dict(boxes=b.open_reports[0].boxes))

    bk, f, cs = book(key, n=40, seed=12)
    boxes = [bytes(bk.sealed[c]) for c in cs]
    ress = [helper_open(key, x) for x in boxes]
    tc, tu = [], []
    for r in range(3):
        t1 = time.perf_counter()
        for x, res in zip(boxes, ress):
            check_open(key, x, res)
        tc.append((time.perf_counter() - t1) / len(boxes))
        t1 = time.perf_counter()
        for x in boxes:
            key.unseal(x)
        tu.append((time.perf_counter() - t1) / len(boxes))
    c_ms, u_ms = statistics.median(tc) * 1e3, statistics.median(tu) * 1e3
    check("timing.consensus_per_box", True, dict(check_ms=round(c_ms, 2), ask_nodes_ms=round(u_ms, 2),
                                                 ratio=round(c_ms / u_ms, 3), boxes=len(boxes), rounds=3))
    times, cons = {False: [], True: []}, []
    for r in range(6):
        for o in ((False, True) if r % 2 == 0 else (True, False)):
            _, dt, hs = run(o, seed=4000 + r, n=60)
            times[o].append(dt)
            if o:
                cons.append(dt - hs)
    o0, o1, oc = statistics.median(times[False]), statistics.median(times[True]), statistics.median(cons)
    check("timing.auction_on_off", True, dict(auction_ms_off=round(o0 * 1e3, 1), auction_ms_on=round(o1 * 1e3, 1),
                                              ratio=round(o1 / o0, 3), consensus_ms_on=round(oc * 1e3, 1),
                                              consensus_ratio=round(oc / o0, 3), rounds=6, bids=61))

    from ecash2.desk import Desk as _Desk
    desks, pt = {}, {False: [], True: []}
    for on in (False, True):
        lt = Lab(Params(n=5, m=7, v=5, u=4, funded_counter=True, auction_helper_open=on), seats=40, seed=7,
                 stake=200_000_000)
        desks[on] = (_Desk(lt), lt.open_account("alice", 50_000_000), lt.open_account("emile", 0, cur="EUR"))
    for r in range(6):
        for on in ((False, True) if r % 2 == 0 else (True, False)):
            dd, at, et = desks[on]
            t1 = time.perf_counter()
            dd.pay_across(at, "USD", et.account, "EUR", 300_000)
            pt[on].append(time.perf_counter() - t1)
    p0, p1 = statistics.median(pt[False]), statistics.median(pt[True])
    check("timing.payment_across_currencies", p1 / p0 <= 1.10, dict(pay_ms_off=round(p0 * 1e3, 1),
                                                                    pay_ms_on=round(p1 * 1e3, 1),
                                                                    ratio=round(p1 / p0, 3), each_arm=6))
    TIMING.update(check_ms_per_box=c_ms, ask_nodes_ms_per_box=u_ms, consensus_ratio_per_box=c_ms / u_ms,
                  auction_ms_off=o0 * 1e3, auction_ms_on=o1 * 1e3, ratio=o1 / o0, consensus_ms_on=oc * 1e3,
                  consensus_ratio=oc / o0, pay_ms_off=p0 * 1e3, pay_ms_on=p1 * 1e3, pay_ratio=p1 / p0)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_open_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
