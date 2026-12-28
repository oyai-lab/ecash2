import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Counter, CurrencyCap

USD, EUR, BTC = 0, 1, 2
D = 10**6

def check(name, ok):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
    return ok

def raises(f, *a, **k):
    try:
        f(*a, **k)
        return False
    except ValueError:
        return True

def others(nets):
    return [-sum(v[c] for who, v in nets.items() if who != "counter") for c in range(3)]

def total(cc, c):
    return sum(abs(cc.pos[h][c]) for h in cc.holders) + cc.outside[c]

def main():
    oks = []

    cc = CurrencyCap([1000, 1000, 1000], ["n1", "n2", "n3"])
    cc.set_outside(USD, -301)
    oks.append(check("a residual of -301 set against a cap of 1000: the holders share 699 exactly (233 each)",
                     [cc.share[h][USD] for h in cc.holders] == [233, 233, 233] and cc.within()))
    cc.set_outside(EUR, 5000)
    oks.append(check("a residual past the cap: the holders share nothing", all(cc.share[h][EUR] == 0 for h in cc.holders)
                     and not cc.within()))
    oks.append(check("growing a euro position is refused, in either direction",
                     not cc.convert("n1", EUR, 1, USD, 1) and not cc.convert("n1", USD, 1, EUR, 1)))
    cc.set_outside(EUR, 0)
    cc.pos["n1"][EUR] = 300
    cc.set_outside(EUR, 600)
    oks.append(check("a holder past its cut share may still come toward zero",
                     cc.convert("n1", USD, 100, EUR, 50) and cc.pos["n1"][EUR] == 250))
    oks.append(check("holders within their shares are stopped when the whole would pass the cap (n2 +100: "
                     "250+100+600 = 950 ok; n3 +60, within its 133: 1010 refused; n3 +50: 1000 ok)",
                     cc.convert("n2", EUR, 100, USD, 10) and not cc.convert("n3", EUR, 60, USD, 6)
                     and cc.convert("n3", EUR, 50, USD, 5) and total(cc, EUR) == 1000))
    oks.append(check("bad residuals refused", raises(cc.set_outside, USD, 1.5)))

    oks.append(check("residual_counts needs lay_off",
                     raises(Counter, 1000.0, currency_cap_usd=1000.0, residual_counts=True)))

    def seller(residual_counts):
        c = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, residual_counts=residual_counts)
        c.quote(USD, EUR, 600 * D)
        p, nets, _ = c.auction(extra=[c.book.commit("eu", EUR, USD, 700 * D)])
        return c, nets
    off, _ = seller(False)
    oks.append(check("off: a seller of 700 euros leaves a euro residual, and the holders still share the whole cap",
                     off.residual_pos[EUR] > 0 and off.ccap.outside == [0, 0, 0]
                     and off.ccap.share["counter"] == off.ccap.caps))

    on, nets = seller(True)
    r_eur, r_usd = on.residual_pos[EUR], on.residual_pos[USD]
    oks.append(check(f"on: the same residual ({r_eur} euro units, {r_usd} dollar units) is set against the caps",
                     r_eur > 0 and on.ccap.outside[EUR] == abs(r_eur) and on.ccap.outside[USD] == abs(r_usd)
                     and on.ccap.share["counter"][EUR] == on.ccap.caps[EUR] - abs(r_eur) and on.ccap.within()))
    held = others(nets)
    oks.append(check("on: every unit the auction moved is still laid off or recorded as residual",
                     all(on.last.laid[k] + on.residual_pos[k] == held[k] for k in range(3))))

    room = on.ccap.caps[EUR] - abs(r_eur)
    q = [float(x) for x in on.posted]
    amt_ok = int((room - 10**4) * q[EUR] / q[USD])
    amt_bad = int((room + 10**5) * q[EUR] / q[USD])
    oks.append(check("on: a conversion past what the residual leaves is refused; within it, converts at once",
                     on.quote(USD, EUR, amt_bad)[0] is None and on.quote(USD, EUR, amt_ok)[0] is not None
                     and on.ccap.within()))
    off.quote(USD, EUR, amt_bad)
    oks.append(check("off: the same conversion goes through (the residual sits beside the cap, uncounted)",
                     off.ccap.pos["counter"][EUR] < 0))

    on2, _ = seller(True)
    inv = on2.inventory()
    sells_eur = sum(a for i, _, a, _ in inv if i == EUR)
    oks.append(check("on: the inventory order offers the euro residual for sale", sells_eur > 0))
    p, nets, _ = on2.auction(extra=[on2.book.commit("us", USD, EUR, 100 * D)])
    oks.append(check("on: a buyer of 100 dollars of euros takes part of it: the residual comes toward zero, not "
                     "turned over, and the holders' room comes back", 0 <= on2.residual_pos[EUR] < r_eur
                     and on2.ccap.outside[EUR] == on2.residual_pos[EUR]
                     and on2.ccap.share["counter"][EUR] == on2.ccap.caps[EUR] - on2.residual_pos[EUR]
                     and on2.ccap.within()))

    r = Counter(allowance_usd=2000.0, nodes=["a", "b", "c"], currency_cap_usd=1500.0, lay_off=True,
                residual_counts=True)
    rnd = random.Random(1066)
    ok_conv = ok_acc = ok_turn = ok_cons = True
    over = grew_res = 0
    for rnd_no in range(40):
        for _ in range(rnd.randint(0, 30)):
            i, j = rnd.sample(range(3), 2)
            amt = max(1, int(rnd.uniform(1, 400) / float(r.posted[i])))
            before = [total(r.ccap, k) for k in range(3)]
            r.quote(i, j, amt, rnd.choice(["a", "b", "c"]))
            after = [total(r.ccap, k) for k in range(3)]
            ok_conv = ok_conv and all(after[k] <= max(r.ccap.caps[k], before[k]) for k in range(3))
        net0 = [r.ccap.net(k) + r.residual_pos[k] for k in range(3)]
        q = [float(x) for x in r.posted]
        extra = []
        for _ in range(rnd.randint(0, 6)):
            i, j = rnd.sample(range(3), 2)
            amt = max(1, int(rnd.uniform(10, 800) / q[i]))
            lim = None if rnd.random() < 0.5 else q[i] / q[j] * rnd.uniform(0.97, 1.03)
            extra.append(r.book.commit(f"x{rnd_no}", i, j, amt, lim))
        res0, ccn0 = list(r.residual_pos), [r.ccap.net(k) for k in range(3)]
        p, nets, _ = r.auction(extra=extra)
        held = others(nets)
        inv_moved = [r.ccap.net(k) + r.residual_pos[k] - net0[k] for k in range(3)]
        ok_acc = ok_acc and all(r.ccap.net(k) - ccn0[k] + r.residual_pos[k] - res0[k] == held[k] for k in range(3))

        ok_turn = ok_turn and all(r.ccap.outside[k] == abs(r.residual_pos[k]) for k in range(3))
        ok_cons = ok_cons and r.shadow.conserved()
        over += sum(1 for k in range(3) if total(r.ccap, k) > r.ccap.caps[k])
        grew_res += sum(1 for k in range(3) if abs(r.residual_pos[k]) > abs(res0[k]))
    big, _ = seller(True)
    p, nets, _ = big.auction(extra=[big.book.commit("us", USD, EUR, 200 * D)])
    oks.append(check("on: a buyer of 200 dollars of euros wants more than the counter offers: the counter's own order "
                     "lays off what it offered, and the buyer's excess becomes the new (short) residual, counted",
                     big.residual_pos[EUR] < 0 and big.ccap.outside[EUR] == -big.residual_pos[EUR]
                     and big.ccap.within()))

    oks.append(check("40 auctions: no instant conversion takes a currency's whole exposure (positions + residual) "
                     "past its cap, or past where it already stood", ok_conv))
    oks.append(check("40 auctions: every unit moved is laid off or recorded as residual, exactly", ok_acc))
    oks.append(check("40 auctions: the residual set against each cap is always the residual held", ok_turn))
    oks.append(check("40 auctions: every pair allowance conserved", ok_cons))
    print(f"(random run: residual grew {grew_res} times; a currency stood past its cap after an auction {over} times, "
          f"MEASURED)")

    print(f"{sum(oks)} of {len(oks)} pass")
    return 0 if all(oks) else 1

if __name__ == "__main__":
    sys.exit(main())
