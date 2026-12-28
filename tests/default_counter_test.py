import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Counter, default_counter

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES = []
TIMING = {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "default_counter_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:500]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def others(nets):
    return [-sum(v[c] for who, v in nets.items() if who != "counter") for c in range(3)]

def bal_of(f, w):
    b = f.bal[w]
    return list(b)

def main():
    d, z = default_counter(), Counter()
    on = (d.lay, d.sys_first, d.sys_full, d.own, d.funds is not None, d.akey is not None,
          getattr(d.funds, "net_release", False), len(d.akey.pk) == 48)
    off = (z.lay, z.sys_first, z.sys_full, z.own, z.funds is None, z.akey is None)
    check("switches.default_all_on", all(on), on)
    check("switches.counter_unchanged", off == (False, False, False, False, True, True), off)

    for hidden in (False, True):
        tag = "hidden" if hidden else "funds"
        bal = {"eu": [0, 20_000 * D, 0], "us": [10_000 * D, 0, 0], "bad": [0, 10_000 * D, 0],
               "payer": [20_000 * D, 0, 0]}
        c = default_counter({k: list(v) for k, v in bal.items()}, hidden=hidden)
        f = c.funds
        c.quote(USD, EUR, 600 * D)
        pos0 = list(c.ccap.pos["counter"])
        conv = c.convert("payer", USD, EUR, 12_000 * D)
        e, _ = c.book.commit("eu", EUR, USD, 11_800 * D)
        u, _ = c.book.commit("us", USD, EUR, 100 * D)
        bad, _ = c.book.commit("bad", EUR, USD, 50 * D)
        c.book.sealed[bad] = b"\x00" * len(c.book.sealed[bad])
        p, nets, _ = c.auction()
        pn = c.ccap.pos["counter"]
        check(f"flow.{tag}.payment_waited_and_filled", not conv.instant and nets.get("payer", [0])[0] == -12_000 * D
              and nets["payer"][EUR] > 0, nets.get("payer"))
        check(f"flow.{tag}.system_bid_full", bool(c.last.sized) and
              min(abs(pn[USD]) / pos0[USD], abs(pn[EUR]) / -pos0[EUR]) <= 1e-6 and
              all(abs(pn[k]) <= abs(pos0[k]) for k in range(3)),
              f"position {pos0} -> {pn}; sized {[(x[3], x[4]) for x in c.last.sized or []]}")
        ok_locks = not f.locks and all(
            [bal_of(f, w)[k] - bal[w][k] for k in range(3)] == nets.get(w, [0, 0, 0]) for w in ("eu", "us", "payer"))
        check(f"flow.{tag}.locks_settle_exactly", ok_locks, {w: nets.get(w) for w in ("eu", "us", "payer")})
        if hidden:
            check(f"flow.{tag}.bad_bid_held", bad in f.held and "bad" not in nets and
                  bal_of(f, "bad")[EUR] == bal["bad"][EUR] - 50 * D, bal_of(f, "bad"))
        else:
            check(f"flow.{tag}.bad_bid_fined", bal_of(f, "bad")[EUR] == bal["bad"][EUR] - 50 * D // 100 and
                  "bad" not in nets, bal_of(f, "bad"))
        check(f"flow.{tag}.accounted", all(c.last.laid[k] + c.residual_pos[k] == others(nets)[k] for k in range(3))
              and all(v >= 0 for w in bal for v in bal_of(f, w)), (c.last.laid, c.residual_pos))

    c = default_counter({"poor": [1 * D, 0, 0]})
    try:
        c.book.commit("poor", USD, EUR, 5 * D)
        check("unfunded.refused", False, "taken")
    except ValueError as x:
        check("unfunded.refused", "funded" in str(x), x)

    t_on, t_off = [], []
    for trial in range(20):
        rnd = random.Random(4104 * 100 + trial)
        quotes = [(*rnd.sample(range(3), 2), rnd.uniform(5, 120)) for _ in range(rnd.randint(1, 15))]
        outs = [(a_, b_, rnd.uniform(50, 800)) for i, j in ((0, 1), (0, 2), (1, 2)) for a_, b_ in ((i, j), (j, i))]
        for full in (False, True):
            bal = {f"x{n}": [10**12] * 3 for n in range(len(outs))}
            r = default_counter(bal) if full else \
                Counter(allowance_usd=10_000.0, currency_cap_usd=10_000.0, lay_off=True, system_first=True)
            for i, j, usd in quotes:
                r.quote(i, j, max(1, int(usd / float(r.posted[i]))))
            q = [float(x) for x in r.posted]
            extra = [r.book.commit(f"x{n}", i, j, max(1, int(usd / q[i]))) for n, (i, j, usd) in enumerate(outs)]
            t0 = time.perf_counter()
            r.auction(extra=[] if full else extra)
            (t_on if full else t_off).append(time.perf_counter() - t0)
    mo, mn = statistics.median(t_off), statistics.median(t_on)
    TIMING.update(auction_ms_plain=round(mo * 1e3, 2), auction_ms_default=round(mn * 1e3, 2), bids=len(outs))
    check("timing.recorded", True, f"auction with {len(outs)} outside bids: median {mo * 1e3:.1f} ms with funds and "
          f"sealing off, {mn * 1e3:.1f} ms default_counter() ({mn / mo:.2f}x; 20 an arm, MEASURED, 2-core lab); "
          "once an interval, not on the payment or fold path")

if __name__ == "__main__":
    main()
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} pass")
    json.dump({"checks": RES, "pass": n, "of": len(RES), "timing": TIMING, "basis": "MEASURED, 2-core lab"},
              open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)
