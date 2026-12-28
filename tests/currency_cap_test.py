import os
import random
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.exchange import MINOR, REF_MAJOR, Counter, CurrencyCap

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

def main():
    oks = []
    cc = CurrencyCap([1000, 1000, 1000], ["n1", "n2", "n3"])
    oks.append(check("each currency's cap is split exactly among the holders (334, 333, 333)",
                     [cc.share[h][EUR] for h in ("n1", "n2", "n3")] == [334, 333, 333] and cc.within()))
    oks.append(check("a holder converts within its share in both currencies", cc.convert("n2", USD, 300, EUR, 300)))
    oks.append(check("over its share in the currency it pays out: refused", not cc.convert("n2", BTC, 10, EUR, 40)))
    oks.append(check("flow that brings a position toward zero is taken",
                     cc.convert("n2", EUR, 300, BTC, 0) and cc.pos["n2"][EUR] == 0))
    oks.append(check("bad amounts refused: negative, fractional, the same currency",
                     raises(cc.convert, "n1", USD, -1, EUR, 0) and raises(cc.convert, "n1", USD, 1.5, EUR, 0)
                     and raises(cc.convert, "n1", USD, 1, USD, 1) and raises(cc.convert, "zz", USD, 1, EUR, 1)))

    rnd = random.Random(3619)
    c5 = CurrencyCap([5000, 4000, 3000], ["a", "b", "c", "d"])
    ok, taken = True, 0
    for _ in range(20_000):
        h = rnd.choice(c5.holders)
        s, b = rnd.sample(range(3), 2)
        if c5.convert(h, s, rnd.randint(0, 900), b, rnd.randint(0, 900)):
            taken += 1
        ok = ok and c5.within()
    oks.append(check(f"20,000 random conversions ({taken} taken): every currency within its cap at every step", ok))

    c6 = CurrencyCap([100, 100, 100], ["only"])
    def burst():
        for _ in range(50):
            c6.convert("only", USD, 1, EUR, 1)
    th = [threading.Thread(target=burst) for _ in range(16)]
    [t.start() for t in th]
    [t.join() for t in th]
    oks.append(check("a 16-thread burst stops at the cap exactly", c6.pos["only"][EUR] == -100 and c6.within()))

    free = Counter(allowance_usd=1000.0)
    caps = Counter(allowance_usd=1000.0, currency_cap_usd=1000.0)
    eur_cap = caps.ccap.caps[EUR]
    oks.append(check("the cap in each currency's own minor units from the reference (EUR 925.925925, BTC 0.01111111)",
                     eur_cap == 925_925_925 and caps.ccap.caps[BTC] == 1_111_111 and caps.ccap.caps[USD] == 1000 * D))
    a = [free.quote(USD, EUR, 600 * D)[0], free.quote(BTC, EUR, 666_666)[0]]
    oks.append(check("without the breaker, $600 into euros by two pairs both convert at once (two allowances)",
                     all(x is not None for x in a)))
    out1, tok1 = caps.quote(USD, EUR, 600 * D)
    btc = 666_666
    out2, _ = caps.quote(BTC, EUR, btc)
    oks.append(check("with the breaker, the second $600 into euros waits: EUR out would pass $1,000",
                     out1 is not None and out2 is None and caps.ccap.pos["counter"][EUR] == -out1))
    oks.append(check("and the pair it would have used gives back its room (no allowance taken by a refusal)",
                     caps.allow.pos[(BTC, EUR) if BTC < EUR else (EUR, BTC)] == 0))
    out3, _ = caps.quote(EUR, BTC, 300 * D)
    oks.append(check("flow that brings euros back is taken", out3 is not None and caps.ccap.pos["counter"][EUR] == -out1 + 300 * D))
    caps.cancel(tok1)
    oks.append(check("cancel gives back both the pair's room and the currency's",
                     caps.ccap.pos["counter"][EUR] == 300 * D and caps.allow.pos[(USD, EUR)] == 0 and caps.ccap.within()))
    conv = caps.convert("payer", USD, EUR, 2000 * D)
    oks.append(check("above the breaker a payment waits as a bid in the auction", not conv.instant and conv.bid is not None))
    caps.auction()
    oks.append(check("positions persist across the auction (laying them off is the next gap)",
                     caps.ccap.pos["counter"][EUR] == 300 * D))

    sh = Counter(allowance_usd=1000.0, nodes=["n1", "n2"], currency_cap_usd=1000.0)
    o1, _ = sh.quote(USD, EUR, 450 * D, "n1")
    o2, _ = sh.quote(USD, EUR, 100 * D, "n1")
    o3, _ = sh.quote(USD, EUR, 100 * D, "n2")
    oks.append(check("with nodes: n1 fills its $500 share of the euro cap, n2 still has its own",
                     o1 is not None and o2 is None and o3 is not None and sh.ccap.within() and sh.shadow.conserved()))
    oks.append(check("a refusal by the breaker leaves the node's pair allowance untouched",
                     sh.shadow.pos["n1"][(USD, EUR)] == 450 * D and sh.shadow.conserved()))
    tight = Counter(allowance_usd=10.0, currency_cap_usd=1000.0)
    o4, _ = tight.quote(USD, EUR, 50 * D)
    oks.append(check("the pair's allowance refuses after the breaker took room: the breaker's room is given back",
                     o4 is None and tight.ccap.pos["counter"] == [0, 0, 0] and tight.allow.pos[(USD, EUR)] == 0))
    off = Counter(allowance_usd=100.0)
    oks.append(check("off by default (no breaker, the counter as before)",
                     off.ccap is None and off.quote(USD, EUR, 10 * D)[0] is not None))

    print(f"{sum(oks)} of {len(oks)} pass")
    return 0 if all(oks) else 1

if __name__ == "__main__":
    sys.exit(main())
