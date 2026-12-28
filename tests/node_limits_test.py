import os
import random
import sys
import time
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Refused
from ecash2.exchange import MINOR, Counter, units, ref_prices
from ecash2.fxlimit import (AuctionConsensus, LimitBoard, NodeLimiter, cert_ok, limits_in_currencies,
                            node_limit_usd, overlimit_evidence, total_bound)

USD, EUR, BTC = 0, 1, 2
D = 10**6

def check(name, ok):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
    return ok

def refused(f, *a):
    try:
        f(*a)
        return False
    except Refused:
        return True

def main():
    oks = []
    t0 = time.time()
    q = units(ref_prices())

    oks.append(check("limit = cap x signers / pool: $1,000,000 x 86 / 10,000 = $8,600",
                     node_limit_usd(1_000_000, 86, 10_000) == 8600))
    whole, honest = total_bound(86, 128, 42)
    oks.append(check(f"bound at 86 of 128, 42 corrupt seats: whole pool {float(whole):.3f} cap (under 2), "
                     f"honest limits only {float(honest):.3f} cap", whole < 2 and honest == whole * Fraction(2, 3)))
    try:
        total_bound(86, 128, 86)
        oks.append(check("no honest signer needed: refused", False))
    except ValueError:
        oks.append(check("no honest signer needed: refused", True))
    per = limits_in_currencies(Fraction(8600), q)
    oks.append(check(f"limit in each currency at the round's prices: {per} (micro-$, micro-EUR, sat)",
                     per[USD] == 8600 * D and per[EUR] == int(Fraction(8600) * 10**18 // q[EUR])
                     and per[BTC] == int(Fraction(8600) * 10**18 // q[BTC])))

    ac = AuctionConsensus(7)
    cert = ac.issue(1, q, ["a", "b"], 100)
    oks.append(check("certificate signed by all seven members holds", cert_ok(cert, ac.vks)))
    c5 = ac.issue(1, q, ["a", "b"], 100, signers=list(ac.keys)[:5])
    c4 = ac.issue(1, q, ["a", "b"], 100, signers=list(ac.keys)[:4])
    oks.append(check("five of seven hold (over two thirds); four of seven do not", cert_ok(c5, ac.vks)
                     and not cert_ok(c4, ac.vks)))
    bad = ac.issue(1, q, ["a", "b"], 100)
    bad.limits["a"] = tuple(x * 10 for x in bad.limits["a"])
    oks.append(check("a limit changed after signing: certificate fails", not cert_ok(bad, ac.vks)))
    other = AuctionConsensus(7)
    oks.append(check("signed by another committee: fails", not cert_ok(other.issue(1, q, ["a"], 100), ac.vks)))

    lim = NodeLimiter("a", ac.vks)
    oks.append(check("no certificate installed: refuses to sign", refused(lim.sign, "x", USD, EUR, 1)))
    oks.append(check("a forged certificate is not installed", refused(lim.install, bad)))
    lim.install(cert)
    L = cert.limits["a"][USD]
    lim.sign("c1", USD, EUR, L - 5)
    oks.append(check("signs up to its limit", lim.room(USD) == 5))
    oks.append(check("refuses one unit past its limit", refused(lim.sign, "c2", USD, EUR, 6)))
    lim.sign("c3", USD, EUR, 5)
    oks.append(check("a penny counts too: the last 5 micro-dollars sign, then nothing",
                     lim.room(USD) == 0 and refused(lim.sign, "c4", USD, BTC, 1)))
    oks.append(check("counts by currency sold: EUR room untouched", lim.room(EUR) == cert.limits["a"][EUR]))
    oks.append(check("the same conversion is not signed twice", refused(lim.sign, "c3", EUR, USD, 1)))
    oks.append(check("an earlier or equal round is not installed", refused(lim.install, cert)))
    lim.install(ac.issue(2, q, ["a", "b"], 100))
    oks.append(check("the next round's certificate resets the count", lim.room(USD) == L))

    ac2 = AuctionConsensus(4)
    cert = ac2.issue(5, q, ["h", "x"], 10)
    honest = NodeLimiter("h", ac2.vks)
    honest.install(cert)
    rng = random.Random(7)
    items, k = [], 0
    while True:
        k += 1
        s = rng.randrange(3)
        b = (s + 1 + rng.randrange(2)) % 3
        amt = rng.randrange(1, max(2, cert.limits["h"][s] // 5))
        try:
            items.append((f"h{k}", s, b, amt, honest.sign(f"h{k}", s, b, amt)))
        except Refused:
            if k > 400:
                break
    oks.append(check(f"an honest node's {len(items)} signatures convict it of nothing",
                     overlimit_evidence(cert, ac2.vks, "h", honest.vk, items) is None))
    cheat = NodeLimiter("x", ac2.vks)
    cheat.install(cert)
    Lx = cert.limits["x"][EUR]
    sig1 = cheat.sign("x1", EUR, USD, Lx)
    cheat.used[EUR] = 0
    sig2 = cheat.sign("x2", EUR, USD, 1)
    ev = [("x1", EUR, USD, Lx, sig1), ("x2", EUR, USD, 1, sig2)]
    oks.append(check("a node that signs one unit past its limit is convicted, in that currency",
                     overlimit_evidence(cert, ac2.vks, "x", cheat.vk, ev) == EUR))
    oks.append(check("the same conversion offered twice is not evidence",
                     overlimit_evidence(cert, ac2.vks, "x", cheat.vk, [ev[0], ev[0]]) is None))
    later = ac2.issue(6, q, ["h", "x"], 10)
    oks.append(check("signatures of one round are not evidence against another round's limit",
                     overlimit_evidence(later, ac2.vks, "x", cheat.vk, ev) is None))
    forged = [ev[0], ("x2", EUR, USD, 1, sig1)]
    oks.append(check("a signature not over its own conversion is not evidence",
                     overlimit_evidence(cert, ac2.vks, "x", cheat.vk, forged) is None))
    oks.append(check("another node's key does not convict x",
                     overlimit_evidence(cert, ac2.vks, "x", honest.vk, ev) is None))

    nodes = [f"n{i}" for i in range(12)]
    board = LimitBoard(nodes, cap_usd=50, signers=6, jury=8, consensus=AuctionConsensus(4))
    ctr = Counter(node_limits=board)
    per_usd = board.cert.limits["n0"][USD]
    oks.append(check(f"each node's limit $25 (cap $50 x 6 signers / 12 nodes): {per_usd} micro-$",
                     per_usd == 25 * D))
    try:
        ctr.convert("p", USD, EUR, 10 * D)
        oks.append(check("no jury named: refused", False))
    except ValueError:
        oks.append(check("no jury named: refused", True))
    jury = nodes[:8]
    cv = ctr.convert("p", USD, EUR, 20 * D, jury=jury)
    cid, sigs = ctr.last_sigs
    oks.append(check("an instant conversion within the signers' limits; six signatures, the first six seats",
                     cv.instant and set(sigs) == set(nodes[:6])))
    cv2 = ctr.convert("p", USD, EUR, 10 * D, jury=jury)
    oks.append(check("next $10 on the same jury: the first six are spent, seats 7 and 8 sign, too few: waits for "
                     "the auction", not cv2.instant and cv2.bid is not None))
    cv3 = ctr.convert("p", USD, EUR, 4 * D, jury=nodes[4:12])
    oks.append(check("$4 on a jury of n4 to n11: n4 and n5 still have $5, so n4 to n9 sign, instant",
                     cv3.instant and set(ctr.last_sigs[1]) == set(nodes[4:10])))
    ctr.auction()
    oks.append(check("after the auction a new round is certified and every count resets",
                     board.round == 2 and all(board.nodes[n].room(USD) == board.cert.limits[n][USD] for n in nodes)))
    oks.append(check("pennies count: one micro-dollar conversion spends one unit of each signer's limit",
                     ctr.convert("p", USD, EUR, 1, jury=jury).instant
                     and all(board.nodes[n].room(USD) == board.cert.limits[n][USD] - 1 for n in nodes[:6])))

    try:
        Counter(node_limits=board, currency_cap_usd=100, lay_off=True)
        oks.append(check("combined with the breaker on positions and the lay-off", True))
    except ValueError as x:
        oks.append(check(f"combined with the breaker on positions and the lay-off: {x}", False))
    try:
        Counter(node_limits=board, nodes=nodes[:3])
        oks.append(check("not combined with the shadow allowance", False))
    except ValueError:
        oks.append(check("not combined with the shadow allowance", True))
    oks.append(check("switch off: a counter as built has no limits", Counter().limits is None))

    for pool, jury_n, need, seed in ((150, 32, 22, 1), (240, 48, 32, 2)):
        rng = random.Random(seed)
        names = [f"m{i}" for i in range(pool)]
        corrupt = set(rng.sample(names, pool // 3))
        cap = Fraction(1000)
        lim_usd = node_limit_usd(cap, need, pool)
        room = {n: lim_usd for n in names}
        amt = cap / 400
        total, fails = Fraction(0), 0
        while fails < 300:
            jury = rng.sample(names, jury_n)
            signers = [n for n in jury if n in corrupt]
            for n in jury:
                if n not in corrupt and room[n] >= amt and len(signers) < need:
                    signers.append(n)
            if len(signers) >= need:
                for n in signers:
                    if n not in corrupt:
                        room[n] -= amt
                total += amt
                fails = 0
            else:
                fails += 1
        ratio = float(total / cap)
        oks.append(check(f"pool {pool}, {need} of {jury_n}, corrupt third signs past every limit: total "
                         f"{ratio:.2f} x cap, within 2 x cap", ratio <= 2.0))

    print(f"{sum(oks)} of {len(oks)} in {time.time() - t0:.1f} s")
    return all(oks)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
