import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Counter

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

def within(c, res0):

    return all(abs(c.residual_pos[k]) <= c.rcap[k] or abs(c.residual_pos[k]) <= abs(res0[k]) or k in c.last.over
               for k in range(3))

def main():
    oks = []
    oks.append(check("the residual capacity needs lay_off",
                     raises(Counter, 1000.0, currency_cap_usd=1000.0, residual_cap_usd=100.0)))
    oks.append(check("a negative capacity is refused",
                     raises(Counter, 1000.0, currency_cap_usd=1000.0, lay_off=True, residual_cap_usd=-1.0)))

    def seller(rcap, extra_eur=(700,), counts=False):
        c = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, residual_counts=counts,
                    residual_cap_usd=rcap)
        c.quote(USD, EUR, 600 * D)
        bids = [c.book.commit(f"eu{n}", EUR, USD, x * D) for n, x in enumerate(extra_eur)]
        res0 = list(c.residual_pos)
        p, nets, _ = c.auction(extra=bids)
        return c, nets, bids, res0

    off, _, _, _ = seller(None)
    oks.append(check("off: no carry, the residual as at 778ab02 (a euro residual past 50 dollars)",
                     off.last.carried is None and off.residual_pos[EUR] * float(off.posted[EUR]) > 50))

    on, nets, bids, res0 = seller(50.0)
    cr = on.last.carried
    oks.append(check(f"on, capacity 50 dollars: the euro residual stays within it ({on.residual_pos[EUR]} <= "
                     f"{on.rcap[EUR]} euro units)", 0 < on.residual_pos[EUR] <= on.rcap[EUR] and within(on, res0)))
    oks.append(check("on: the seller's order is carried in part, and what was filled plus what is carried is its amount",
                     len(cr) == 1 and cr[0][0] == bids[0][0] and cr[0][1] == "eu0" and cr[0][4] + cr[0][5] == 700 * D
                     and 0 < cr[0][4] < 700 * D and on.last.bought[bids[0][0]] > 0))
    held = others(nets)
    oks.append(check("on: every unit the auction moved is laid off or recorded as residual",
                     all(on.last.laid[k] + on.residual_pos[k] - res0[k] == held[k] for k in range(3))))
    oks.append(check("on: the carried part waits in the next book under its own bidder", len(on.queued) == 1
                     and on.queued[0] == cr[0][6] and on.queued[0][1][:4] == ("eu0", EUR, USD, cr[0][5])))
    p, nets2, _ = on.auction(extra=[on.book.commit("us", USD, EUR, 300 * D)])
    oks.append(check("on: the next auction opens and fills the carried part whole (a buyer of 300 dollars of euros "
                     "there, itself carried in part as far as the euro capacity needs)",
                     on.last.bought.get(cr[0][6][0], 0) > 0 and "eu0" in nets2 and "eu0" not in
                     [x[1] for x in on.last.carried] and on.last.over == []))

    two, _, bids2, res0 = seller(50.0, extra_eur=(200, 500))
    cr2 = two.last.carried
    oks.append(check("two sellers (200 then 500 euros): only the later one is carried, the earlier filled whole",
                     [x[1] for x in cr2] == ["eu1"] and two.last.bought[bids2[0][0]] > 0 and within(two, res0)))

    tz = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, residual_cap_usd=50.0)
    tz.residual_pos[EUR] = 400 * D
    tz.residual_pos[USD] = -400 * D
    r0 = list(tz.residual_pos)
    tz.auction(extra=[tz.book.commit("us", USD, EUR, 100 * D)])
    oks.append(check("a residual past the capacity: a buyer bringing it toward zero in both currencies is not carried",
                     tz.last.carried == [] and 0 <= tz.residual_pos[EUR] < r0[EUR]
                     and r0[USD] < tz.residual_pos[USD] <= 0))
    tz.auction(extra=[tz.book.commit("eu", EUR, USD, 10 * D)])
    oks.append(check("...and a seller pushing it farther is carried whole (nothing of it fills)",
                     len(tz.last.carried) == 1 and tz.last.carried[0][4] == 0 and tz.last.carried[0][5] == 10 * D))

    lim = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, residual_cap_usd=10.0)
    q = [float(x) for x in lim.posted]
    lb = lim.book.commit("eu", EUR, USD, 500 * D, q[EUR] / q[USD] * 0.97)
    mb = lim.book.commit("em", EUR, USD, 50 * D)
    r0 = list(lim.residual_pos)
    lim.auction(extra=[lb, mb])
    cl = lim.last.carried
    oks.append(check("a market and a limit seller: the market one is carried whole first, then the limit one in part, "
                     "keeping its limit; nothing is left over", {x[1]: x for x in cl}["em"][4] == 0
                     and 0 < {x[1]: x for x in cl}["eu"][4] < 500 * D and {x[1]: x for x in cl}["eu"][6][1][4] == lb[1][4] and lim.last.over == []
                     and within(lim, r0)))

    inv = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0, lay_off=True, residual_cap_usd=0.0)
    inv.quote(USD, EUR, 600 * D)
    inv.auction(extra=[inv.book.commit("eu", EUR, USD, 700 * D)])
    oks.append(check("capacity zero: the seller is carried down to what the inventory order takes; the residual "
                     "stays zero", all(x[1] == "eu" for x in inv.last.carried) and inv.residual_pos[EUR] == 0))

    def random_run(rcap, seed=1071):
        r = Counter(allowance_usd=2000.0, nodes=["a", "b", "c"], currency_cap_usd=1500.0, lay_off=True,
                    residual_counts=True, residual_cap_usd=rcap)
        rnd = random.Random(seed)
        st = {"bound": True, "acc": True, "sum": True, "next": True, "cons": True, "carried": 0, "over": 0,
              "worst": 0.0, "secs": 0.0, "pending": []}
        for rnd_no in range(40):
            for _ in range(rnd.randint(0, 30)):
                i, j = rnd.sample(range(3), 2)
                amt = max(1, int(rnd.uniform(1, 400) / float(r.posted[i])))
                r.quote(i, j, amt, rnd.choice(["a", "b", "c"]))
            q = [float(x) for x in r.posted]
            extra, amounts = [], {}
            for _ in range(rnd.randint(0, 6)):
                i, j = rnd.sample(range(3), 2)
                amt = max(1, int(rnd.uniform(10, 800) / q[i]))
                lim_ = None if rnd.random() < 0.5 else q[i] / q[j] * rnd.uniform(0.97, 1.03)
                c = r.book.commit(f"x{rnd_no}", i, j, amt, lim_)
                extra.append(c)
                amounts[c[0]] = amt
            for c, o in r.queued:
                amounts[c] = o[3]
            res0, ccn0 = list(r.residual_pos), [r.ccap.net(k) for k in range(3)]
            t0 = time.perf_counter()
            p, nets, _ = r.auction(extra=extra)
            st["secs"] += time.perf_counter() - t0
            held = others(nets)
            st["acc"] = st["acc"] and all(r.ccap.net(k) - ccn0[k] + r.residual_pos[k] - res0[k] == held[k]
                                          for k in range(3))
            st["cons"] = st["cons"] and r.shadow.conserved() and all(r.ccap.outside[k] == abs(r.residual_pos[k])
                                                                     for k in range(3))
            again = {c for c, *_ in (r.last.carried or [])}
            st["next"] = st["next"] and all(r.last.bought.get(c, 0) > 0 or c in again for c in st["pending"])
            st["again"] = st.get("again", 0) + sum(1 for c in st["pending"] if c in again)
            if rcap is not None:
                st["bound"] = st["bound"] and within(r, res0)
                st["sum"] = st["sum"] and all(f + x == amounts[c] for c, _, _, _, f, x, _ in r.last.carried)
                st["carried"] += len(r.last.carried)
                st["over"] += len(r.last.over)
                st["pending"] = [nb[0] for *_, nb in r.last.carried if nb[1][4] is None]
                st["lim"] = st.get("lim", 0) + sum(1 for *_, nb in r.last.carried if nb[1][4] is not None)
                st["worst"] = max([st["worst"]] + [abs(r.residual_pos[k]) / r.rcap[k] for k in range(3)])
            else:
                st["worst"] = max([st["worst"]] + [abs(r.residual_pos[k]) * float(r.posted[k]) / 300 for k in range(3)])
        return st

    off_r = random_run(None)
    on_r = random_run(300.0)
    oks.append(check(f"40 auctions, capacity 300 dollars: the residual never passes it, save toward zero (worst {on_r['worst']:.3f} of the capacity; without it "
                     f"{off_r['worst']:.2f} times 300 dollars)", on_r["bound"] and on_r["over"] == 0))
    oks.append(check(f"40 auctions: {on_r['carried']} orders carried, filled plus carried equal to each one's amount",
                     on_r["sum"] and on_r["carried"] > 0))
    oks.append(check(f"40 auctions: every carried market order is opened in the next auction and filled there or carried "
                     f"again ({on_r.get('again', 0)} carried again; {on_r.get('lim', 0)} limit orders carried, which "
                     f"fill only where the next price meets their limit)",
                     on_r["next"]))
    oks.append(check("40 auctions: every unit moved laid off or recorded as residual, exactly; allowances and caps "
                     "conserved", on_r["acc"] and on_r["cons"] and off_r["acc"]))
    print(f"(MEASURED) capacity 300 dollars: carried {on_r['carried']}, over {on_r['over']}, worst residual "
          f"{on_r['worst']:.3f} of capacity; auctions {on_r['secs']:.1f} s for 40 (off: {off_r['secs']:.1f} s); "
          f"off: worst residual {off_r['worst']:.2f} x 300 dollars")
    n = sum(oks)
    print(f"residual_cap_test: {n} of {len(oks)} passed")
    return n == len(oks)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
