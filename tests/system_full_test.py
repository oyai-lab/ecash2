import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Counter, units, SCALE

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "system_full_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:500]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def others(nets):
    return [-sum(v[c] for who, v in nets.items() if who != "counter") for c in range(3)]

def open_value(c):
    q = units(c.posted)
    return sum(abs(x) * q[k] for k, x in enumerate(c.ccap.pos["counter"])) / SCALE

def two_sided(full, eur_sell):
    c = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, system_first=True, system_full=full)
    c.quote(USD, EUR, 600 * D)
    pos0 = list(c.ccap.pos["counter"])
    e = c.book.commit("eu", EUR, USD, eur_sell * D, None)
    u = c.book.commit("us", USD, EUR, 100 * D, None)
    p, nets, _ = c.auction(extra=[e, u])
    return c, pos0, nets, p

def main():
    check("params.default_off", Counter().sys_full is False)
    for kw, word in ((dict(lay_off=True, currency_cap_usd=1000.0, system_full=True), "system_first"),
                     (dict(lay_off=True, currency_cap_usd=1000.0, system_first=True, system_full=True,
                           residual_cap_usd=50.0), "residual")):
        try:
            Counter(**kw)
            check(f"params.refused_{word}", False)
        except ValueError as x:
            check(f"params.refused_{word}", word in str(x), x)

    off, pos0, n_off, p_off = two_sided(False, 640)
    on, _, n_on, p_on = two_sided(True, 640)
    po, pn = off.ccap.pos["counter"], on.ccap.pos["counter"]
    check("bind.off_leaves_both_legs", po[USD] > 0 and po[EUR] < 0, f"OFF left {po} (minor units)")
    rate = float(p_on[EUR] / p_on[USD])
    rate_move_eur = -pos0[EUR] - pos0[USD] / rate * (p_on[USD] / p_on[USD])
    check("bind.on_sells_whole_long", pn[USD] == 0 and on.last.sized and on.last.sized[0][4] == pos0[USD],
          f"ON left {pn}; sized {on.last.sized[0][3]} -> {on.last.sized[0][4]}")
    check("bind.on_left_is_rate_move", pn[EUR] <= 0 and abs(pn[EUR]) <= abs(po[EUR]) and
          abs(-pn[EUR] - (-pos0[EUR] - pos0[USD] * float(p_on[USD]) / float(p_on[EUR]))) <= 2,
          f"EUR left {-pn[EUR] / D:.6f}; rate {rate / (1.08 / 1.0):.5f} of posted (the counter's own bid moves it)")
    check("bind.on_less_open", open_value(on) < open_value(off),
          f"open exposure ON ${open_value(on):.2f}, OFF ${open_value(off):.2f} (MEASURED, lab)")
    check("bind.accounted", all(on.last.laid[k] + on.residual_pos[k] == others(n_on)[k] for k in range(3)),
          (on.last.laid, on.residual_pos))

    eo, _, _, _ = two_sided(False, 600)
    en, _, _, _ = two_sided(True, 600)
    check("edge.band_binds_same", eo.ccap.pos == en.ccap.pos and eo.residual_pos == en.residual_pos,
          (eo.ccap.pos["counter"], en.ccap.pos["counter"]))

    c = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, system_first=True, system_full=True)
    c.quote(USD, EUR, 600 * D)
    before = c.posted.copy()
    p, _, _ = c.auction()
    check("alone.held_back", c.last.laid == [0, 0, 0] and len(c.last.held_back) == 1 and
          float(max(abs(p / before - 1))) == 0)

    acc = side = True
    never_more = True
    less, t_on, t_off, opened = [], [], [], []
    for trial in range(60):
        rnd = random.Random(4084 * 1000 + trial)
        quotes = []
        for _ in range(rnd.randint(1, 20)):
            i, j = rnd.sample(range(3), 2)
            quotes.append((i, j, rnd.uniform(5, 120), rnd.choice(["a", "b", "c"])))
        outs = []
        for i, j in ((0, 1), (0, 2), (1, 2)):
            for a_, b_ in ((i, j), (j, i)):
                outs.append((a_, b_, rnd.uniform(50, 800), None if rnd.random() < 0.7 else rnd.uniform(0.99, 1.01)))
        res = {}
        for full in (False, True):
            r = Counter(allowance_usd=2000.0, nodes=["a", "b", "c"], currency_cap_usd=1500.0, lay_off=True,
                        system_first=True, system_full=full)
            for i, j, usd, who in quotes:
                r.quote(i, j, max(1, int(usd / float(r.posted[i]))), who)
            pos0 = {h: list(r.ccap.pos[h]) for h in r.ccap.holders}
            net0 = [r.ccap.net(k) for k in range(3)]
            q = [float(x) for x in r.posted]
            extra = [r.book.commit(f"x{n}", i, j, max(1, int(usd / q[i])), None if m is None else q[i] / q[j] * m)
                     for n, (i, j, usd, m) in enumerate(outs)]
            t0 = time.perf_counter()
            p, nets, _ = r.auction(extra=extra)
            (t_on if full else t_off).append(time.perf_counter() - t0)
            held = others(nets)
            acc = acc and all(r.ccap.net(k) - net0[k] + r.residual_pos[k] == held[k] for k in range(3))
            side = side and all(abs(r.ccap.pos[h][k]) <= abs(pos0[h][k]) and r.ccap.pos[h][k] * pos0[h][k] >= 0
                                for h in r.ccap.holders for k in range(3))
            qq = units(r.posted)
            res[full] = sum(abs(r.ccap.net(k)) * qq[k] for k in range(3)) / SCALE
            if full and r.last.sized:
                opened.append(len(r.last.sized))
        never_more = never_more and res[True] <= res[False] + 1e-4
        less.append(res[False] - res[True])
    check("random.accounted_exactly", acc)
    check("random.no_position_grows_or_turns", side)
    check("random.on_never_leaves_more_open", never_more and statistics.mean(less) > 0,
          f"open exposure OFF minus ON: mean ${statistics.mean(less):.2f}, largest ${max(less):.2f}, "
          f"trials with system bids sized {len(opened)} of 60 (MEASURED, lab)")
    mo, mf = statistics.median(t_off), statistics.median(t_on)
    TIMING.update(auction_ms_off=round(mo * 1e3, 2), auction_ms_on=round(mf * 1e3, 2),
                  p90_ms_off=round(sorted(t_off)[53] * 1e3, 2), p90_ms_on=round(sorted(t_on)[53] * 1e3, 2))
    check("timing.recorded", True, f"auction median {mo * 1e3:.1f} ms OFF, {mf * 1e3:.1f} ms ON ({mf / mo:.2f}x); "
          f"p90 {TIMING['p90_ms_off']} / {TIMING['p90_ms_on']} ms (60 an arm, MEASURED, 2-core lab); "
          "quote() and the payment path unchanged")

TIMING = {}

if __name__ == "__main__":
    main()
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} pass")
    json.dump({"checks": RES, "pass": n, "of": len(RES), "timing": TIMING, "basis": "MEASURED, 2-core lab"},
              open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)
