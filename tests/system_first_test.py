import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Counter

USD, EUR, BTC = 0, 1, 2
D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "system_first_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def others(nets):
    return [-sum(v[c] for who, v in nets.items() if who != "counter") for c in range(3)]

def worse(on, limit_up=1.01):
    c = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, system_first=on)
    c.quote(USD, EUR, 600 * D)
    pos0 = list(c.ccap.pos["counter"])
    q = [float(x) for x in c.posted]
    lim = None if limit_up is None else q[EUR] / q[USD] * limit_up
    bid = c.book.commit("eu", EUR, USD, 700 * D, lim)
    p, nets, _ = c.auction(extra=[bid])
    rate_eu = float(p[EUR] / p[USD])
    return c, pos0, nets, rate_eu, q

def main():
    check("params.default_off", Counter().sys_first is False)
    try:
        Counter(system_first=True)
        check("params.needs_lay_off", False)
    except ValueError as x:
        check("params.needs_lay_off", "lay_off" in str(x), x)

    off, pos0, nets_off, r_off, q = worse(False)
    on, pos0b, nets_on, r_on, _ = worse(True)
    check("worse.off_does_not_fill", off.last.laid == [0, 0, 0] and off.ccap.pos["counter"] == pos0,
          (off.last.laid, r_off / (q[EUR] / q[USD])))
    inv_on = [c for c, b in on.last.bought.items() if b] if on.last.bought else []
    got = others(nets_on)
    check("worse.on_fills_at_clearing_rate", any(x != 0 for x in on.last.laid) and
          all(abs(a) <= abs(b) for a, b in zip(on.ccap.pos["counter"], pos0b)) and
          abs(on.ccap.pos["counter"][USD]) < abs(pos0b[USD]),
          f"laid {on.last.laid}; position {pos0b} -> {on.ccap.pos['counter']}; euro at {r_on / (q[EUR] / q[USD]):.4f}"
          f" of posted, the seller's own rate; bids filled {len(inv_on)}")
    check("worse.on_accounted", all(on.last.laid[k] + on.residual_pos[k] == got[k] for k in range(3)),
          (on.last.laid, on.residual_pos, got))

    a, p0a, na, ra, _ = worse(False, None)
    b, p0b, nb, rb, _ = worse(True, None)
    check("same.market_seller_same_lay_off", a.last.laid == b.last.laid and a.ccap.pos == b.ccap.pos,
          (a.last.laid, b.last.laid))

    for on_ in (False, True):
        c = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, system_first=on_)
        c.quote(USD, EUR, 600 * D)
        before = c.posted.copy()
        p, _, _ = c.auction()
        moved = float(max(abs(p / before - 1)))
        check(f"alone.{'on' if on_ else 'off'}_nothing_laid_rate_still", c.last.laid == [0, 0, 0] and
              c.residual_pos == [0, 0, 0] and moved == 0 and (len(c.last.held_back) == 1 if on_ else True),
              f"largest rate move {moved:.4%} (MEASURED)")

    r = Counter(allowance_usd=2000.0, nodes=["a", "b", "c"], currency_cap_usd=1500.0, lay_off=True, system_first=True)
    rnd = random.Random(4046)
    ok_acc = ok_side = ok_fill = True
    for no in range(40):
        for _ in range(rnd.randint(0, 30)):
            i, j = rnd.sample(range(3), 2)
            r.quote(i, j, max(1, int(rnd.uniform(1, 400) / float(r.posted[i]))), rnd.choice(["a", "b", "c"]))
        net0 = [r.ccap.net(k) for k in range(3)]
        pos0 = {h: list(r.ccap.pos[h]) for h in r.ccap.holders}
        q = [float(x) for x in r.posted]
        extra = []
        for _ in range(rnd.randint(0, 6)):
            i, j = rnd.sample(range(3), 2)
            lim = None if rnd.random() < 0.5 else q[i] / q[j] * rnd.uniform(0.97, 1.03)
            extra.append(r.book.commit(f"x{no}", i, j, max(1, int(rnd.uniform(10, 800) / q[i])), lim))
        res0 = list(r.residual_pos)
        n_inv = len(r.inventory())
        p, nets, _ = r.auction(extra=extra)
        held = others(nets)
        ok_acc = ok_acc and all(r.ccap.net(k) - net0[k] + r.residual_pos[k] - res0[k] == held[k] for k in range(3))
        ok_side = ok_side and all(abs(r.ccap.pos[h][k]) <= abs(pos0[h][k]) and r.ccap.pos[h][k] * pos0[h][k] >= 0
                                  for h in r.ccap.holders for k in range(3))
        filled = sum(1 for cm, bl in r.last.bought.items() if bl) if r.last.bought else 0
        ok_fill = ok_fill and filled >= n_inv - len(r.last.held_back)
    check("random.accounted_exactly", ok_acc)
    check("random.no_position_grows_or_turns", ok_side)
    check("random.inventory_bids_fill", ok_fill)

if __name__ == "__main__":
    main()
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} pass")
    json.dump({"checks": RES, "pass": n, "of": len(RES), "basis": "MEASURED, lab"}, open(OUT, "w"), indent=1)
    sys.exit(0 if n == len(RES) else 1)
