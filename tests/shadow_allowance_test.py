import os
import random
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import SHADOW_UNIT, Counter, ShadowAllowance

PAIR = (0, 1)
PAIRS = [(0, 1), (0, 2), (1, 2)]

def check(name, ok):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
    return ok

def raises(f, *a):
    try:
        f(*a)
        return False
    except ValueError:
        return True

def main():
    oks = []
    nodes = ["n1", "n2", "n3"]
    s = ShadowAllowance(PAIRS, nodes, 1000)
    oks.append(check("the floor is split exactly among the nodes (334, 333, 333)",
                     [s.share[n][PAIR] for n in nodes] == [334, 333, 333] and s.conserved()))
    oks.append(check("a node converts at once within its own share", s.convert("n2", PAIR, 333)))
    oks.append(check("one unit more is refused at that node (wait for the auction)", not s.convert("n2", PAIR, 1)))
    oks.append(check("another node still has its own room", s.convert("n1", PAIR, 300)))
    oks.append(check("flow the other way releases room (two-way netting)",
                     s.convert("n2", PAIR, -200) and s.convert("n2", PAIR, 150) and s.pos["n2"][PAIR] == 283))
    oks.append(check("a conversion that moves a position toward zero is always taken",
                     s.convert("n2", PAIR, -283) and s.pos["n2"][PAIR] == 0))
    oks.append(check("a node can build the opposite position up to its share", s.convert("n2", PAIR, -333)
                     and not s.convert("n2", PAIR, -1)))
    oks.append(check("a node hands unused room to another; the shares' sum is unchanged",
                     s.transfer("n3", "n1", PAIR, 100) and s.share["n1"][PAIR] == 434 and s.conserved()))
    oks.append(check("room under a position cannot be handed over", not s.transfer("n2", "n1", PAIR, 1)))
    oks.append(check("an unknown node, a fraction of a unit and a zero transfer are refused",
                     raises(s.convert, "zz", PAIR, 1) and raises(s.convert, "n1", PAIR, 0.5)
                     and raises(s.transfer, "n1", "n2", PAIR, 0)))
    s.undo("n1", PAIR, 300)
    oks.append(check("undo gives back a conversion whose payment never came", s.pos["n1"][PAIR] == 0 and s.conserved()))

    s2 = ShadowAllowance([PAIR], ["a", "b"], 1000)
    for _ in range(100):
        s2.convert("a", PAIR, 400)
        s2.convert("a", PAIR, -400)
    s2.convert("b", PAIR, 500)
    G = s2.gross[PAIR]
    s2.new_era()
    oks.append(check(f"the next era's allowance is alpha * gross flow when above the floor ({G} -> {s2.cap[PAIR]})",
                     G == 80_500 and s2.cap[PAIR] == 2415))
    oks.append(check("an open position carries into the new era inside its node's new share",
                     s2.pos["b"][PAIR] == 500 and s2.share["b"][PAIR] >= 500 and s2.conserved()))
    s3 = ShadowAllowance([PAIR], ["a", "b"], 1000)
    s3.convert("a", PAIR, 500)
    s3.floor = 100
    s3.new_era()
    oks.append(check("a shrinking allowance never falls under the open positions (takes effect as they offset)",
                     s3.cap[PAIR] == 500 and s3.share["a"][PAIR] == 500 and s3.share["b"][PAIR] == 0
                     and s3.conserved() and not s3.convert("b", PAIR, 1) and s3.convert("a", PAIR, -500)))

    s4 = ShadowAllowance([PAIR], [f"n{i}" for i in range(8)], 8000)
    took = []

    def burst(node):
        for _ in range(500):
            if s4.convert(node, PAIR, 7):
                took.append(7)

    ts = [threading.Thread(target=burst, args=(f"n{i % 8}",)) for i in range(16)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    oks.append(check("two threads per node converting at once never pass any node's share (S12)",
                     all(abs(s4.pos[n][PAIR]) <= 1000 for n in s4.nodes) and s4.conserved()
                     and sum(took) == sum(s4.pos[n][PAIR] for n in s4.nodes)))

    rnd = random.Random(3619)
    s5 = ShadowAllowance(PAIRS, ["p", "q", "r", "s"], 10_000)
    ok = True
    for step in range(20_000):
        n, pr = rnd.choice(s5.nodes), rnd.choice(PAIRS)
        k = rnd.random()
        if k < 0.85:
            s5.convert(n, pr, rnd.randint(-900, 900) or 1)
        elif k < 0.97:
            m = rnd.choice(s5.nodes)
            if m != n:
                s5.transfer(n, m, pr, rnd.randint(1, 500))
        else:
            s5.new_era()
        ok = ok and s5.conserved()
    oks.append(check("20,000 random conversions, transfers and eras: shares sum to A, every |E| within its share, "
                     "the net within A", ok))

    c = Counter(allowance_usd=100.0, nodes=["n1", "n2"])
    oks.append(check("with the shadow allowance on, a conversion naming no node is refused",
                     raises(c.quote, 0, 1, 10 * 10**6)))
    out, tok = c.quote(0, 1, 40 * 10**6, "n1")
    oks.append(check("n1 converts $40 at once; its position is 40,000,000 shadow units (micro-dollars)",
                     out is not None and c.shadow.pos["n1"][(0, 1)] == 40 * SHADOW_UNIT))
    out2, _ = c.quote(0, 1, 20 * 10**6, "n1")
    out3, _ = c.quote(0, 1, 20 * 10**6, "n2")
    oks.append(check("n1 has no room for $20 more; n2 does", out2 is None and out3 is not None))
    c.cancel(tok)
    oks.append(check("cancel gives n1's room back", c.shadow.pos["n1"][(0, 1)] == 0 and c.shadow.conserved()))
    conv = c.convert("payer", 0, 1, 60 * 10**6, node="n1")
    oks.append(check("above the node's room a payment waits as a bid in the auction", not conv.instant and conv.bid is not None))
    era = c.shadow.era
    c.auction()
    oks.append(check("each auction starts a new allowance era", c.shadow.era == era + 1 and c.shadow.conserved()))
    d = Counter(allowance_usd=100.0)
    oks.append(check("without nodes the counter is as before (one allowance per pair, no node named)",
                     d.shadow is None and d.quote(0, 1, 10 * 10**6)[0] is not None))

    print(f"{sum(oks)} of {len(oks)} pass")
    return 0 if all(oks) else 1

if __name__ == "__main__":
    sys.exit(main())
