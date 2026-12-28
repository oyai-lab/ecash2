import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import zk
from ecash2.auctionkey import R_ORD, AuctionShort, DealerFree, ThresholdAuctionKey, _lagrange0, seal
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import default_counter

D = 10**6
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "dkg_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def main():
    t0 = time.time()
    check("off_in_Params", Params().auction_key_dkg is False)
    check("off_in_intro126", default_params().auction_key_dkg is False)
    check("needs_funded_counter", refused(auction_key_dkg=True) is not None)
    from ecash2.desk import Desk
    lab = Lab(Params(**seed_preset("intro126", auction_key_dkg=True)), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.akey.dkg is not None)

    k = ThresholdAuctionKey(7, 5, dkg=True)
    o = ("a", 0, 1, 500, None, "n1")
    check("opens_with_5_of_7", k.unseal(seal(k.pk, o)) == o)

    xs = [1, 3, 4, 6, 7]
    X = None
    for i, lam in zip(xs, _lagrange0(xs)):
        term = zk.G * zk.sc(k.dkg.share[i] * lam % R_ORD)
        X = term if X is None else X + term
    check("five_shares_give_the_public_key", zk.pt_bytes(X) == k.pk)
    check("no_node_holds_the_key", all(zk.pt_bytes(zk.G * zk.sc(s)) != k.pk for s in k.dkg.share.values()))
    check("check_values_public", all(k.dkg.Y[i] == zk.G * zk.sc(k.dkg.share[i]) for i in range(1, 8)))
    k.silent = {2, 5}
    check("two_silent_still_opens", k.unseal(seal(k.pk, o)) == o)
    k.silent = {2, 5, 6}
    try:
        k.unseal(seal(k.pk, o))
        check("three_silent_waits", False)
    except AuctionShort:
        check("three_silent_waits", True)
    k2 = ThresholdAuctionKey(7, 5, dkg=True, bad_dealers=(3, 6))
    check("bad_dealers_named_and_left_out", sorted(i for _, i in k2.dkg.complaints) == [3, 6]
          and k2.dkg.qual == [1, 2, 4, 5, 7] and k2.unseal(seal(k2.pk, o)) == o, k2.dkg.complaints)
    try:
        DealerFree(3, 2, bad=(1, 2, 3))
        check("none_left_refused", False)
    except ValueError as e:
        check("none_left_refused", True, e)

    def run(dkg, seed):
        r = random.Random(seed)
        who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(30)}
        c = default_counter({w: list(v) for w, v in who.items()}, key=ThresholdAuctionKey(7, 5, dkg=dkg))
        for w in who:
            si = r.randrange(3)
            ti = (si + r.randrange(1, 3)) % 3
            c.book.commit(w, si, ti, r.randrange(1, 2_000) * (D if si != 2 else 1_000))
        t1 = time.perf_counter()
        c.auction()
        return c, time.perf_counter() - t1

    a, _ = run(False, 5)
    b, _ = run(True, 5)
    check("counter.same_nets_as_dealt_key", a.last.nets == b.last.nets and b.last.fined == [])
    mk = {False: [], True: []}
    for _ in range(5):
        for dk in (False, True):
            t1 = time.perf_counter()
            ThresholdAuctionKey(7, 5, dkg=dk)
            mk[dk].append(time.perf_counter() - t1)
    times = {False: [], True: []}
    for r in range(6):
        for o2 in ((False, True) if r % 2 == 0 else (True, False)):
            times[o2].append(run(o2, 4000 + r)[1])
    o0, o1 = statistics.median(times[False]), statistics.median(times[True])
    check("timing.measured", True, dict(auction_ms_off=round(o0 * 1e3, 1), auction_ms_on=round(o1 * 1e3, 1),
                                        ratio=round(o1 / o0, 3), rounds=6, bids=30,
                                        key_ms_dealer=round(statistics.median(mk[False]) * 1e3, 1),
                                        key_ms_dealer_free=round(statistics.median(mk[True]) * 1e3, 1)))
    TIMING.update(auction_ms_off=o0 * 1e3, auction_ms_on=o1 * 1e3, ratio=o1 / o0,
                  key_ms_dealer=statistics.median(mk[False]) * 1e3, key_ms_dealer_free=statistics.median(mk[True]) * 1e3)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_dkg_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
