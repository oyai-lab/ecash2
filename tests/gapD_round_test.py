import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, default_params, seed_preset
from ecash2.exchange import Book, Funds, clear, default_counter, settle, settle_round
from ecash2.prefund_zk import HiddenFunds

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapD", "round_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:500]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def state(f):
    return ({w: list(v) for w, v in f.bal.items()}, dict(f.locks),
            {w: [repr(x) for x in v] for w, v in getattr(f, "ledger", {}).items()})

def funded_book(F, rng, nbid):
    who = [f"w{i}" for i in range(nbid)]
    bal = {w: [50_000 * D, 50_000 * D, 10**8] for w in who}
    f = F(bal, net_release=True, min_fine=1)
    bk = Book(funds=f)
    ops = []
    for w in who:
        s = rng.randrange(3)
        t = (s + rng.randrange(1, 3)) % 3
        amt = rng.randrange(1, 5_000) * (D if s != BTC else 1_000)
        ops.append(bk.commit(w, s, t, amt))
    bk.close()
    for c, o in ops:
        bk.open(c, o)
    b, s, t, a, L = bk.arrays()
    p, _, ex = clear(s, t, a, L)
    nets, _ = settle(b, s, t, a, p, ex)
    return f, bk, p, ex, nets

def main():
    t0 = time.time()

    check("off_in_Params", Params().auction_round_atomic is False)
    check("on_in_intro126", default_params().auction_round_atomic is True)
    check("earlier_intro126",
          Params(**seed_preset("intro126", auction_round_atomic=False)).auction_round_atomic is False)
    check("needs_funded_counter", refused(auction_round_atomic=True) is not None, refused(auction_round_atomic=True))
    check("bool_only", refused(funded_counter=True, auction_round_atomic=1) is not None)
    from ecash2.desk import Desk
    lab = Lab(default_params(), seats=300, seed=3, stake=200 * D)
    check("desk_counter_takes_it", Desk(lab).counter.round_atomic is True)
    lab0 = Lab(Params(**seed_preset("intro126", auction_round_atomic=False)), seats=300, seed=3, stake=200 * D)
    check("desk_counter_earlier", Desk(lab0).counter.round_atomic is False)

    for F, tag in ((Funds, "funds"), (HiddenFunds, "hidden")):
        same, rounds = 0, 0
        for k in range(40 if F is Funds else 8):
            rng = random.Random(593 + k)
            n = rng.choice([1, 2, 5, 12])
            fa, ba, p, ex, nets = funded_book(F, random.Random(593 + k), n)
            fb, bb, p2, ex2, _ = funded_book(F, random.Random(593 + k), n)
            ba.settle_funds(p, ex)
            bb.settle_funds(p2, ex2, atomic=True, nets=nets)
            same += fa.bal == fb.bal and not fa.locks and not fb.locks
            rounds += 1
        check(f"same.{tag}", same == rounds, dict(rounds=rounds, same=same))

    for F, tag in ((Funds, "funds"), (HiddenFunds, "hidden")):
        f, bk, p, ex, nets = funded_book(F, random.Random(11), 6)
        before = state(f)
        b, s, t, a, L = bk.arrays()
        items = [(c, int(a[i]), int(t[i]), 1) for i, c in enumerate(bk.order)]
        items[-1] = (items[-1][0], int(a[-1]) + 1, items[-1][2], 1)
        try:
            settle_round(f, items)
            r = None
        except ValueError as e:
            r = str(e)
        check(f"all_none.{tag}.checked_first", r is not None and state(f) == before, r)

        orig = f.settle_lock
        calls = []

        def boom(c, *x):
            calls.append(c)
            if len(calls) == 4:
                raise RuntimeError("a step fails part way")
            return orig(c, *x)
        f.settle_lock = boom
        items = [(c, 0, int(t[i]), 0) for i, c in enumerate(bk.order)]
        try:
            settle_round(f, items)
            r = None
        except RuntimeError as e:
            r = str(e)
        del f.settle_lock
        check(f"all_none.{tag}.undone_part_way", r is not None and len(calls) == 4 and state(f) == before,
              dict(steps_before_failure=len(calls) - 1))

        bk.settle_funds(p, ex, atomic=True, nets=nets)
        check(f"all_none.{tag}.settles_after", not f.locks)

    f, bk, p, ex, nets = funded_book(Funds, random.Random(12), 5)
    before = state(f)
    w = next(iter(nets))
    bad = {k: list(v) for k, v in nets.items()}
    bad[w][0] += 1
    try:
        bk.settle_funds(p, ex, atomic=True, nets=bad)
        r = None
    except ValueError as e:
        r = str(e)
    check("nets.differ_refused_whole", r is not None and state(f) == before, r)

    bal = {"eu": [0, 20_000 * D, 0], "us": [10_000 * D, 0, 0], "payer": [20_000 * D, 0, 0]}
    res = {}
    for on in (False, True):
        c = default_counter({k: list(v) for k, v in bal.items()}, round_atomic=on)
        c.quote(USD, EUR, 600 * D)
        c.convert("payer", USD, EUR, 12_000 * D)
        c.book.commit("eu", EUR, USD, 11_800 * D)
        c.book.commit("us", USD, EUR, 100 * D)
        c.auction()
        res[on] = ({w: list(v) for w, v in c.funds.bal.items()}, list(c.posted), len(c.funds.locks))
    check("counter.same_as_off", res[True] == res[False], res[True][0])

    times = {False: [], True: []}
    for r in range(8):
        for on in ((False, True) if r % 2 == 0 else (True, False)):
            rng = random.Random(1000 + r)
            who = {f"b{i}": [10**6 * D, 10**6 * D, 10**10] for i in range(60)}
            c = default_counter({k: list(v) for k, v in who.items()}, round_atomic=on)
            for w in who:
                s = rng.randrange(3)
                tt = (s + rng.randrange(1, 3)) % 3
                c.book.commit(w, s, tt, rng.randrange(1, 2_000) * (D if s != BTC else 1_000))
            t1 = time.perf_counter()
            c.auction()
            times[on].append(time.perf_counter() - t1)
    off, on_ = statistics.median(times[False]), statistics.median(times[True])
    check("timing.measured", True, dict(auction_ms_off=round(off * 1e3, 2), auction_ms_on=round(on_ * 1e3, 2),
                                        ratio=round(on_ / off, 3), rounds=8, bids=60))
    TIMING.update(auction_ms_off=off * 1e3, auction_ms_on=on_ * 1e3, ratio=on_ / off)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = dict(test="gapD_round_test", passed=sum(r["pass"] for r in RES), total=len(RES),
               seconds=round(time.time() - t0, 1), timing=TIMING, checks=RES)
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['passed']} of {out['total']} in {out['seconds']} s")
    return out["passed"] == out["total"]

TIMING = {}

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
