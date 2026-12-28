import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import Counter, pair_offsets, units, SCALE, SHADOW_UNIT

USD, EUR, BTC = 0, 1, 2
D = 10**6

def check(name, ok):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
    return ok

def main():
    oks = []

    oks.append(check("a pair long USD short EUR (+100): USD down 60, EUR up 80 frees 60",
                     pair_offsets({(0, 1): 100}, {0: -60, 1: 80}) == {(0, 1): 60}))
    oks.append(check("wrong sides (USD up, EUR down) free nothing; one currency alone frees nothing",
                     pair_offsets({(0, 1): 100}, {0: 60, 1: -80}) == {} and pair_offsets({(0, 1): 100}, {0: -60}) == {}))
    oks.append(check("a pair the other way (-100: long EUR, short USD) is freed by EUR down, USD up",
                     pair_offsets({(0, 1): -100}, {1: -30, 0: 40}) == {(0, 1): 30}))
    oks.append(check("smallest first, each unit of budget spent once: (0,1)+50 then (0,2)+200 from USD -100",
                     pair_offsets({(0, 1): 50, (0, 2): 200}, {0: -100, 1: 50, 2: 100}) == {(0, 1): 50, (0, 2): 50}))
    rnd = random.Random(1062)
    ok = True
    pairs = [(0, 1), (0, 2), (1, 2)]
    for _ in range(5000):
        pos = {pr: rnd.choice([0, rnd.randint(-500, 500)]) for pr in pairs}
        bud = {c: rnd.choice([0, rnd.randint(-400, 400)]) for c in range(3)}
        got = pair_offsets(pos, bud)
        for c in range(3):
            used = sum(d for pr, d in got.items() if c in pr)
            ok = ok and used <= abs(bud[c])
        ok = ok and all(0 < d <= abs(pos[pr]) for pr, d in got.items())
    oks.append(check("5,000 random cases: per currency the pairs freed never exceed what was laid off; none past zero", ok))

    def run(flag):
        c = Counter(allowance_usd=1000.0, currency_cap_usd=5000.0, lay_off=True, pair_offset=flag)
        first, _ = c.quote(USD, EUR, 600 * D)
        blocked = c.quote(USD, EUR, 500 * D)[0] is None
        c.auction(extra=[c.book.commit("eu", EUR, USD, 700 * D)])
        return c, first, blocked
    c, first, blocked = run(True)
    pr = c.allow.pos[(0, 1)]
    oks.append(check(f"600 dollars in, a seller of 700 euros: the counter is flat, so the pair comes from 600 to {pr}",
                     first is not None and blocked and pr == 0 and c.ccap.pos["counter"] == [0, 0, 0]))
    oks.append(check("room freed: the 500-dollar conversion the pair refused before the auction converts at once after it",
                     c.quote(USD, EUR, 500 * D)[0] is not None))
    c0, _, _ = run(False)
    oks.append(check("with pair_offset=False (as d3df563) the pair stays at 600 and still refuses it",
                     c0.allow.pos[(0, 1)] == 600.0 and c0.quote(USD, EUR, 500 * D)[0] is None and c0.last.pairs_freed == {}))

    r = Counter(allowance_usd=2000.0, nodes=["a", "b", "c"], currency_cap_usd=1500.0, lay_off=True)
    rnd = random.Random(3651)
    ok_bound = ok_side = ok_cons = True
    freed_any = flats = 0
    for rn in range(40):
        for _ in range(rnd.randint(0, 30)):
            i, j = rnd.sample(range(3), 2)
            amt = max(1, int(rnd.uniform(1, 400) / float(r.posted[i])))
            r.quote(i, j, amt, rnd.choice(["a", "b", "c"]))
        cc0 = {h: list(r.ccap.pos[h]) for h in r.ccap.holders}
        sp0 = {h: dict(r.shadow.pos[h]) for h in r.shadow.nodes}
        q = [float(x) for x in r.posted]
        extra = []
        for _ in range(rnd.randint(0, 6)):
            i, j = rnd.sample(range(3), 2)
            amt = max(1, int(rnd.uniform(10, 800) / q[i]))
            lim = None if rnd.random() < 0.5 else q[i] / q[j] * rnd.uniform(0.97, 1.03)
            extra.append(r.book.commit(f"x{rn}", i, j, amt, lim))
        p, _, _ = r.auction(extra=extra)
        qq = units(p)
        per = SCALE // SHADOW_UNIT
        for h in r.shadow.nodes:
            got = r.last.pairs_freed.get(h, {})
            freed_any += len(got)
            flat = all(x == 0 for x in r.ccap.pos[h])
            flats += flat and bool(got)
            for k in range(3):
                laid_val = abs(r.ccap.pos[h][k] - cc0[h][k]) * qq[k] // per
                ok_bound = ok_bound and (flat or sum(d for pr, d in got.items() if k in pr) <= laid_val)
            for pr, e0 in sp0[h].items():
                e1 = r.shadow.pos[h][pr]
                ok_side = ok_side and abs(e1) <= abs(e0) and e1 * e0 >= 0 and abs(e0) - abs(e1) == got.get(pr, 0)
        ok_cons = ok_cons and r.shadow.conserved() and r.ccap.within()
    oks.append(check(f"40 auctions, three nodes: pairs freed {freed_any} times, never more than laid off in each currency (save {flats} holders left flat, cleared)",
                     ok_bound and freed_any > 0))
    oks.append(check("40 auctions: a pair only comes toward zero, never turns over, and only by what pairs_freed says", ok_side))
    oks.append(check("40 auctions: every pair allowance conserved, every currency within its cap", ok_cons))

    t = Counter(allowance_usd=1000.0, currency_cap_usd=5000.0, lay_off=True)
    t.quote(USD, EUR, 600 * D)
    t.auction(extra=[t.book.commit("eu", EUR, USD, 200 * D)])
    qq = units(t.posted)
    laid_eur = t.last.laid[EUR] * qq[EUR] / SCALE
    left = t.allow.pos[(0, 1)]
    oks.append(check(f"200 euros against 600 dollars in: the pair comes down by the euros laid off ({600 - left:.2f} of "
                     f"{laid_eur:.2f} dollars), the rest stays",
                     t.ccap.pos["counter"][EUR] < 0 and 0 < left < 600 and abs((600 - left) - laid_eur) < 1e-6))

    off = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0)
    off.quote(USD, EUR, 100 * D)
    off.auction()
    oks.append(check("off by default: nothing laid off, the pair position stays (as before)",
                     off.last.pairs_freed is None and off.allow.pos[(0, 1)] == 100.0))

    print(f"{sum(oks)} of {len(oks)} pass")
    return 0 if all(oks) else 1

if __name__ == "__main__":
    sys.exit(main())
