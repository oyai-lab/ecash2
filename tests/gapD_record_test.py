import dataclasses
import json
import os
import random
import statistics
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import default_counter, verify_record

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES, TIMING = [], {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "record_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:500]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def round_of(rng, nb=20, sum_clear=False, position=True):
    who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(nb)}
    who["payer"] = [10**6 * D, 0, 0]
    c = default_counter({k: list(v) for k, v in who.items()}, record_check=True, sum_clear=sum_clear)
    if position:
        c.quote(USD, EUR, rng.randrange(100, 900) * D)
    c.convert("payer", USD, EUR, 12_000 * D)
    for w in list(who)[:nb]:
        s = rng.randrange(3)
        t = (s + rng.randrange(1, 3)) % 3
        c.book.commit(w, s, t, rng.randrange(1, 3_000) * (D if s != BTC else 1_000))
    c.auction()
    return c

def main():
    t0 = time.time()
    check("off_in_Params", Params().auction_record_check is False)
    check("on_in_intro126", default_params().auction_record_check is True)
    check("earlier_intro126",
          Params(**seed_preset("intro126", auction_record_check=False)).auction_record_check is False)
    check("needs_funded_counter", refused(auction_record_check=True) is not None, refused(auction_record_check=True))
    check("bool_only", refused(funded_counter=True, auction_record_check=1) is not None)
    from ecash2.desk import Desk
    lab = Lab(default_params(), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.record_check is True)
    lab0 = Lab(Params(**seed_preset("intro126", auction_record_check=False)), seats=300, seed=3, stake=200 * D)
    check("desk_counter_earlier", Desk(lab0).counter.record_check is False)

    for sc in (False, True):
        good, n, sized = 0, 0, 0
        for k in range(15):
            c = round_of(random.Random(564 + k), nb=random.Random(k).choice([1, 3, 10, 30]), sum_clear=sc)
            good += c.last.record_ok and verify_record(c.last.record) is None
            sized += bool(c.last.sized)
            n += 1
        check(f"holds.{'sum' if sc else 'plain'}", good == n, dict(rounds=n, held=good, with_system_bid=sized))
    c = default_counter({}, record_check=True)
    c.auction()
    check("holds.empty_round", c.last.record_ok, c.last.record_why)

    c = round_of(random.Random(7), nb=12)
    R = c.last.record
    check("refused.base_holds", verify_record(R) is None)
    w0 = next(w for w in R.nets if w != "counter")
    w1 = next(w for w in R.nets if w not in ("counter", w0))

    def nets_with(f):
        n = {w: list(v) for w, v in R.nets.items()}
        f(n)
        return n

    def bump_net(n):
        n[w0][0] += 1

    def move_net(n):
        n[w0][0] += 1
        n[w1][0] -= 1
    k = next(i for i, x in enumerate(R.bought) if x)
    bids = list(R.bids)
    more = bids + [("c" * 64, "x", USD, EUR, 5 * D, None)]
    cases = {
        "price_one_bit": dataclasses.replace(R, prices=(R.prices[0], float(np.nextafter(R.prices[1], 1)),
                                                        R.prices[2])),
        "fill": dataclasses.replace(R, bought=R.bought[:k] + (R.bought[k] + 1,) + R.bought[k + 1:]),
        "net": dataclasses.replace(R, nets=nets_with(bump_net)),
        "net_moved_between_bidders": dataclasses.replace(R, nets=nets_with(move_net)),
        "counter_order": dataclasses.replace(R, counter=(R.counter[0] + 1,) + R.counter[1:]),
        "bid_amount": dataclasses.replace(R, bids=tuple(bids[:k] + [bids[k][:4] + (bids[k][4] + 1,) + bids[k][5:]]
                                                        + bids[k + 1:])),
        "bid_dropped": dataclasses.replace(R, bids=tuple(bids[:-1]), bought=R.bought[:-1]),
        "bid_added": dataclasses.replace(R, bids=tuple(more), bought=R.bought + (0,)),
        "clearing_named_wrongly": dataclasses.replace(R, clearing="other"),
    }
    for name, bad in cases.items():
        why = verify_record(bad)
        check(f"refused.{name}", why is not None, why)

    times = {False: [], True: []}
    for r in range(8):
        for on in ((False, True) if r % 2 == 0 else (True, False)):
            rng = random.Random(2000 + r)
            who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(60)}
            c = default_counter({k: list(v) for k, v in who.items()}, record_check=on)
            for w in who:
                s = rng.randrange(3)
                t = (s + rng.randrange(1, 3)) % 3
                c.book.commit(w, s, t, rng.randrange(1, 2_000) * (D if s != BTC else 1_000))
            t1 = time.perf_counter()
            c.auction()
            times[on].append(time.perf_counter() - t1)
    off, on_ = statistics.median(times[False]), statistics.median(times[True])
    check("timing.measured", True, dict(auction_ms_off=round(off * 1e3, 2), auction_ms_on=round(on_ * 1e3, 2),
                                        ratio=round(on_ / off, 3), rounds=8, bids=60))
    TIMING.update(auction_ms_off=off * 1e3, auction_ms_on=on_ * 1e3, ratio=on_ / off)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_record_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
