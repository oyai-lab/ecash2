import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Counter, CurrencyCap, ref_prices, share_back

USD, EUR, BTC = 0, 1, 2
D = 10**6

def check(name, ok):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
    return ok

def raises(f, *a):
    try:
        f(*a)
        return False
    except ValueError:
        return True

def others(nets):
    return [-sum(v[c] for who, v in nets.items() if who != "counter") for c in range(3)]

def main():
    oks = []

    oks.append(check("share_back: floors in proportion, the remainder one each to the first with room ([4, 2, 1])",
                     share_back([5, 3, 2], 7) == [4, 2, 1]))
    oks.append(check("share_back: all, none, and bad requests refused",
                     share_back([5, 3, 2], 10) == [5, 3, 2] and share_back([5, 3], 0) == [0, 0]
                     and raises(share_back, [5, 3], 9) and raises(share_back, [5, -1], 1)
                     and raises(share_back, [5, 3], 1.5)))
    rnd = random.Random(1060)
    ok = True
    for _ in range(5000):
        m = [rnd.choice([0, rnd.randint(1, 10**9)]) for _ in range(rnd.randint(1, 7))]
        x = rnd.randint(0, sum(m))
        p = share_back(m, x)
        ok = ok and sum(p) == x and all(0 <= a <= b for a, b in zip(p, m))
    oks.append(check("5,000 random splits: exact sum, no holder given more than its own", ok))

    cc = CurrencyCap([10**6] * 3, ["n1", "n2", "n3"])
    cc.pos["n1"][USD], cc.pos["n2"][USD], cc.pos["n3"][USD] = 300, 100, -50
    done = cc.lay_off(USD, -200)
    oks.append(check("the counter gave away 200: the long holders come down 3:1 (150, 50), the short one untouched",
                     done == -200 and [cc.pos[h][USD] for h in ("n1", "n2", "n3")] == [150, 50, -50]))
    done = cc.lay_off(USD, -1000)
    oks.append(check("more than the long side holds: only what brings it to zero is applied (-200), none past zero",
                     done == -200 and [cc.pos[h][USD] for h in ("n1", "n2", "n3")] == [0, 0, -50] and cc.within()))
    done = cc.lay_off(USD, 20)
    oks.append(check("holdings received bring the short holder toward zero", done == 20 and cc.pos["n3"][USD] == -30))

    oks.append(check("laying off needs the breaker on positions", raises(Counter, 1000.0, (1.0, 1.08, 90_000.0), None, None, True)))

    c = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True)
    out, _ = c.quote(USD, EUR, 600 * D)
    inv = c.inventory()
    oks.append(check("the inventory order sells the long currency for the short one, at the posted rate",
                     len(inv) == 1 and inv[0][:2] == (USD, EUR) and 0 < inv[0][2] <= 600 * D))
    before = c.posted.copy()
    p, nets, _ = c.auction()
    oks.append(check("with no one on the other side: nothing laid off, the price does not move, positions as they were",
                     c.last.laid == [0, 0, 0] and c.residual_pos == [0, 0, 0] and (p == before).all()
                     and c.ccap.pos["counter"] == [600 * D, -out, 0]))

    bid = c.book.commit("eu", EUR, USD, 700 * D)
    net0 = [c.ccap.net(k) for k in range(3)]
    p, nets, _ = c.auction(extra=[bid])
    held = others(nets)
    oks.append(check("a seller of 700 euros: the counter's dollar and euro positions are laid off to zero",
                     c.ccap.pos["counter"] == [0, 0, 0] and c.ccap.within()))
    oks.append(check("every unit the auction moved is laid off or recorded as residual (minus the other bidders' nets)",
                     all(c.last.laid[k] + c.residual_pos[k] == held[k] and c.last.laid[k] == -net0[k] for k in range(3))))

    s = Counter(allowance_usd=1000.0, nodes=["n1", "n2"], currency_cap_usd=1000.0, lay_off=True)
    s.quote(USD, EUR, 300 * D, "n1")
    s.quote(USD, EUR, 100 * D, "n2")
    e1, e2 = s.ccap.pos["n1"][EUR], s.ccap.pos["n2"][EUR]
    u1, u2 = s.ccap.pos["n1"][USD], s.ccap.pos["n2"][USD]
    bid = s.book.commit("eu", EUR, USD, 200 * D)
    p, nets, _ = s.auction(extra=[bid])
    held = others(nets)
    want_e = share_back([-e1, -e2], held[EUR])
    want_u = share_back([u1, u2], -held[USD])
    oks.append(check(f"200 euros against nodes short 3:1: shared back {want_e} euro units, {want_u} dollar units",
                     s.ccap.pos["n1"][EUR] == e1 + want_e[0] and s.ccap.pos["n2"][EUR] == e2 + want_e[1]
                     and s.ccap.pos["n1"][USD] == u1 - want_u[0] and s.ccap.pos["n2"][USD] == u2 - want_u[1]
                     and abs(want_e[0] * e2 - want_e[1] * e1) <= -e1 - e2 and s.residual_pos == [0, 0, 0]))
    oks.append(check("after it: every currency within its cap, the pair allowances conserved",
                     s.ccap.within() and s.shadow.conserved()))
    full = Counter(allowance_usd=1000.0, currency_cap_usd=500.0, lay_off=True)
    first, _ = full.quote(USD, EUR, 450 * D)
    blocked = full.quote(USD, EUR, 100 * D)[0] is None
    full.auction(extra=[full.book.commit("eu", EUR, USD, 400 * D)])
    oks.append(check("room freed: a conversion the breaker refused before the auction converts at once after it",
                     first is not None and blocked and full.quote(USD, EUR, 100 * D)[0] is not None))

    r = Counter(allowance_usd=2000.0, nodes=["a", "b", "c"], currency_cap_usd=1500.0, lay_off=True)
    rnd = random.Random(3622)
    ok_acc = ok_side = ok_inv = ok_cap = True
    for rnd_no in range(40):
        for _ in range(rnd.randint(0, 30)):
            i, j = rnd.sample(range(3), 2)
            amt = max(1, int(rnd.uniform(1, 400) / float(r.posted[i])))
            r.quote(i, j, amt, rnd.choice(["a", "b", "c"]))
        net0 = [r.ccap.net(k) for k in range(3)]
        pos0 = {h: list(r.ccap.pos[h]) for h in r.ccap.holders}
        inv = r.inventory()
        q = [float(x) for x in r.posted]
        ok_inv = ok_inv and all(sum(a for i2, _, a, _ in inv if i2 == k) <= max(net0[k], 0) for k in range(3))
        ok_inv = ok_inv and all(sum(r.bounds(i2, j2, a)[1] for i2, j2, a, _ in inv if j2 == k) <= max(-net0[k], 0)
                                for k in range(3))
        extra = []
        for _ in range(rnd.randint(0, 6)):
            i, j = rnd.sample(range(3), 2)
            amt = max(1, int(rnd.uniform(10, 800) / q[i]))
            lim = None if rnd.random() < 0.5 else q[i] / q[j] * rnd.uniform(0.97, 1.03)
            extra.append(r.book.commit(f"x{rnd_no}", i, j, amt, lim))
        res0 = list(r.residual_pos)
        p, nets, _ = r.auction(extra=extra)
        held = others(nets)
        ok_acc = ok_acc and all(r.ccap.net(k) - net0[k] + r.residual_pos[k] - res0[k] == held[k] for k in range(3))
        ok_side = ok_side and all(abs(r.ccap.pos[h][k]) <= abs(pos0[h][k]) and r.ccap.pos[h][k] * pos0[h][k] >= 0
                                  for h in r.ccap.holders for k in range(3))
        ok_cap = ok_cap and r.ccap.within() and r.shadow.conserved()
    oks.append(check("40 auctions: every unit moved is laid off or recorded as residual, exactly", ok_acc))
    oks.append(check("40 auctions: no node's position grows or turns over in an auction", ok_side))
    oks.append(check("40 auctions: the inventory order never sells more than held nor buys past a short", ok_inv))
    oks.append(check("40 auctions: every currency within its cap, every pair allowance conserved", ok_cap))

    off = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0)
    off.quote(USD, EUR, 100 * D)
    off.auction()
    oks.append(check("off by default: no inventory order, positions persist (as before)",
                     off.last.laid is None and off.ccap.pos["counter"][USD] == 100 * D))

    print(f"{sum(oks)} of {len(oks)} pass")
    return 0 if all(oks) else 1

if __name__ == "__main__":
    sys.exit(main())
