import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import AuctionKey, Counter, Funds

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES = []
TIMING = {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "own_bids_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:500]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(name, fn, word):
    try:
        fn()
        check(name, False, "taken")
    except ValueError as x:
        check(name, word in str(x), x)

def others(nets):
    return [-sum(v[c] for who, v in nets.items() if who != "counter") for c in range(3)]

def counter(sealed, full=True, **kw):
    f = Funds({"eu": [0, 10_000 * D, 0], "us": [10_000 * D, 0, 0], "bad": [0, 10_000 * D, 0]}, net_release=True) \
        if sealed else None
    return Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, system_first=True, system_full=full,
                   own_bids=True, funds=f, auction_key=AuctionKey() if sealed else None, **kw), f

def main():
    cap = dict(currency_cap_usd=1000.0, lay_off=True)
    check("params.default_off", Counter().own is False)
    refused("params.needs_lay_off", lambda: Counter(own_bids=True), "lay_off")
    refused("params.funds_without_own_refused", lambda: Counter(**cap, funds=Funds({}, net_release=True)), "lay_off")
    refused("params.sealed_without_own_refused", lambda: Counter(**cap, auction_key=AuctionKey()), "lay_off")
    try:
        Counter(**cap, own_bids=True, funds=Funds({}, net_release=True), auction_key=AuctionKey())
        check("params.with_own_taken", True)
    except ValueError as x:
        check("params.with_own_taken", False, x)
    refused("params.residual_still_refused", lambda: Counter(**cap, own_bids=True, residual_cap_usd=50.0,
                                                             funds=Funds({}, net_release=True)), "residual")

    c, f = counter(True)
    c.quote(USD, EUR, 600 * D)
    pos0 = list(c.ccap.pos["counter"])
    bal0 = {k: list(v) for k, v in f.bal.items()}
    e, _ = c.book.commit("eu", EUR, USD, 640 * D)
    u, _ = c.book.commit("us", USD, EUR, 100 * D)
    bad, _ = c.book.commit("bad", EUR, USD, 50 * D)
    hidden = all(c.book.commits[x] is None for x in (e, u, bad)) and \
        all(str(640 * D).encode() not in c.book.sealed[x] for x in (e,))
    c.book.sealed[bad] = b"\x00" * len(c.book.sealed[bad])
    p, nets, _ = c.auction()
    check("hidden.no_amount_before_close", hidden)
    pn = c.ccap.pos["counter"]
    check("together.system_bid_full", pn[USD] == 0 and c.last.sized and c.last.sized[0][4] == pos0[USD]
          and "counter" not in f.bal, f"position {pos0} -> {pn}; sized {c.last.sized}")
    check("together.locks_settle_exactly", not f.locks and all(
        [f.bal[w][k] - bal0[w][k] for k in range(3)] == nets.get(w, [0, 0, 0]) for w in ("eu", "us")),
        {w: nets.get(w) for w in ("eu", "us")})
    fine = 50 * D // 100
    check("together.bad_bid_fined", f.burned[EUR] == fine and f.bal["bad"][EUR] == bal0["bad"][EUR] - fine
          and "bad" not in nets, f"burned {f.burned}")
    check("together.accounted", all(c.last.laid[k] + c.residual_pos[k] == others(nets)[k] for k in range(3)),
          (c.last.laid, c.residual_pos))
    plain, _ = counter(False)
    plain.quote(USD, EUR, 600 * D)
    x1 = plain.book.commit("eu", EUR, USD, 640 * D)
    x2 = plain.book.commit("us", USD, EUR, 100 * D)
    pp, pnets, _ = plain.auction(extra=[x1, x2])
    check("together.same_as_unsealed", plain.ccap.pos == c.ccap.pos and list(pp) == list(p) and
          all(pnets[w] == nets[w] for w in ("eu", "us")), f"positions {plain.ccap.pos['counter']} / {pn}")

    acc = side = locks = nonneg = moved = True
    t_on, t_off = [], []
    for trial in range(40):
        rnd = random.Random(4021 * 1000 + trial)
        quotes = [(*rnd.sample(range(3), 2), rnd.uniform(5, 120)) for _ in range(rnd.randint(1, 15))]
        outs = []
        for i, j in ((0, 1), (0, 2), (1, 2)):
            for a_, b_ in ((i, j), (j, i)):
                outs.append((a_, b_, rnd.uniform(50, 800), None if rnd.random() < 0.7 else rnd.uniform(0.99, 1.01)))
        drop = rnd.randrange(len(outs)) if rnd.random() < 0.5 else None
        for sealed in (False, True):
            bal = {f"x{n}": [10**12, 10**12, 10**12] for n in range(len(outs))}
            fs = Funds({k: list(v) for k, v in bal.items()}, net_release=True) if sealed else None
            r = Counter(allowance_usd=2000.0, currency_cap_usd=1500.0, lay_off=True, system_first=True,
                        system_full=True, own_bids=True, funds=fs, auction_key=AuctionKey() if sealed else None)
            for i, j, usd in quotes:
                r.quote(i, j, max(1, int(usd / float(r.posted[i]))))
            pos0 = list(r.ccap.pos["counter"])
            net0 = [r.ccap.net(k) for k in range(3)]
            q = [float(x) for x in r.posted]
            extra = []
            for n, (i, j, usd, m) in enumerate(outs):
                cm = r.book.commit(f"x{n}", i, j, max(1, int(usd / q[i])), None if m is None else q[i] / q[j] * m)
                if sealed and n == drop:
                    r.book.sealed[cm[0]] = b"\x01" * len(r.book.sealed[cm[0]])
                if not sealed and n != drop:
                    extra.append(cm)
            t0 = time.perf_counter()
            _, nets, _ = r.auction(extra=[] if sealed else extra)
            (t_on if sealed else t_off).append(time.perf_counter() - t0)
            held = others(nets)
            acc = acc and all(r.ccap.net(k) - net0[k] + r.residual_pos[k] == held[k] for k in range(3))
            side = side and all(abs(r.ccap.pos["counter"][k]) <= abs(pos0[k]) and
                                r.ccap.pos["counter"][k] * pos0[k] >= 0 for k in range(3))
            if sealed:
                locks = locks and not fs.locks
                nonneg = nonneg and all(v >= 0 for b in fs.bal.values() for v in b)
                for w, b in bal.items():
                    fined = [0, 0, 0]
                    if w == f"x{drop}":
                        i, j, usd, m = outs[drop]
                        fined[i] = max(1, int(usd / q[i])) // 100
                    moved = moved and [fs.bal[w][k] - b[k] + fined[k] for k in range(3)] == nets.get(w, [0, 0, 0])
    check("random.accounted_exactly", acc)
    check("random.no_position_grows_or_turns", side)
    check("random.every_lock_released_or_fined", locks)
    check("random.no_balance_below_zero", nonneg)
    check("random.balances_move_by_settled_net", moved)
    mo, mn = statistics.median(t_off), statistics.median(t_on)
    TIMING.update(auction_ms_plain=round(mo * 1e3, 2), auction_ms_funded_sealed=round(mn * 1e3, 2))
    check("timing.recorded", True, f"auction median {mo * 1e3:.1f} ms unfunded and unsealed, {mn * 1e3:.1f} ms funded "
          f"and sealed ({mn / mo:.2f}x; 40 an arm, MEASURED, 2-core lab); the payment path does not change")

if __name__ == "__main__":
    main()
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} pass")
    json.dump({"checks": RES, "pass": n, "of": len(RES), "timing": TIMING, "basis": "MEASURED, 2-core lab"},
              open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)
