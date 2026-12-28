import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import strike
from ecash2.core import (Lab, Params, Refused, Stall, head_digest, rep_skip_ask_msg, signer_places,
                         sigs_ok, verifier_places)

RESULTS = []
D = 1_000_000

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d

def case(on, rot=False):
    P = Params(n=50, m=54, v=17, u=15, strike=True, strike_draw=120, strike_need=61, strike_gap=0.0,
               rep_skip_query=on, key_rotation=rot)
    lab = Lab(P, seats=300, seed=7, stake=200_000 * D)
    clk = Clock()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep)
    lab.roster.strike_book = book
    shop, other = lab.open_account("shop", 0), lab.open_account("other", 0)
    w = lab.open_account("a1", 1_000_000)
    if rot:
        lab.tick()
    places = signer_places(P, lab.roster, w.head)
    vps = set(verifier_places(P, lab.roster, w.head))
    for s in places:
        lab.net.checkers[s].behavior = "rotten"
    h = places[1]
    lab.net.checkers[h].behavior = "honest"
    req = w.build([{"payee": shop.account, "amount": 10_000}], [])
    A = w.collect(req, skip_refusers=False)
    silent = [s for s in places if s not in vps and s != h][-4:]
    lab.set_behavior(silent, "silent")
    head = dict(w.head)
    reqB = w.build([{"payee": other.account, "amount": 10_000}], [])
    caught = []
    for c in lab.net.checkers.values():
        if c.seat not in places:
            def wrap(f):
                def g(*a, **k):
                    try:
                        return f(*a, **k)
                    except Refused as x:
                        caught.append(x.why)
                        raise
                return g
            c._rep_skip_check = wrap(c._rep_skip_check)
    orig = w.collect
    w.collect = lambda r, avoid=(), skip_refusers=False: orig(r, avoid=[h], skip_refusers=skip_refusers)
    try:
        B, got = strike.pay(w, book, [{"payee": other.account, "amount": 10_000}])
        out = ("certified", B, got)
    except (Stall, Refused) as x:
        out = ("refused", str(getattr(x, "why", x))[:80] + "; replacement: " + "; ".join(sorted(set(caught))), None)
    finally:
        w.collect = orig
    return P, lab, book, head, places, h, silent, A, out, reqB

def main():
    t0 = time.time()
    P, lab, book, head, places, h, silent, A, out, _ = case(False)
    check("off: copy A carries the honest place h", h in A.sigs)
    check("off: copy B, without h, is certified by replacements of struck places (no one asks h)",
          out[0] == "certified" and sigs_ok(P, lab.roster, out[1]) is None and out[2],
          f"{out[0]}, {len(out[2] or {})} replaced")

    P, lab, book, head, places, h, silent, A, out, _ = case(True)
    check("on: copy B is refused: a replacement asked h and found A",
          out[0] == "refused" and "conflicting signature" in out[1], out[1] if out[0] == "refused" else "certified")
    slot = head_digest(head)
    struck = sorted(book.struck_nodes.get(slot, ()))
    check("on: the places were struck all the same (the strike is unchanged)", len(struck) >= 1, f"{len(struck)} struck")

    node = struck[0]
    rep = book.replaced[node]
    e = book.rep_epoch[node]
    hc = lab.net.checkers[h]
    rc = lab.net.checkers[rep]

    def ask(asker=rep, for_=node, ep=e, key=None):
        k = (key or lab.net.checkers[asker]).sk
        return {"head": head, "from": asker, "for": for_, "epoch": ep,
                "sig": k.sign(rep_skip_ask_msg(head, h, asker, for_, ep)).signature.hex()}
    good = ask()
    check("on: h answers the replacement's question", hc._skip_ask_ok(good, head["account"], head["index"]) and
          lab.net.query(h, head["account"], head["index"], good) is not None)
    stranger = next(s for s in lab.net.checkers if s not in places and s not in book.replaced.values())
    check("on: a seat that is no replacement, naming the struck place, gets no answer",
          not hc._skip_ask_ok(ask(asker=stranger), head["account"], head["index"]))
    unstruck = next(s for s in places[2:] if s not in struck)
    check("on: the replacement naming a place not struck gets no answer",
          not hc._skip_ask_ok(ask(for_=unstruck), head["account"], head["index"]))
    check("on: the replacement naming another epoch gets no answer",
          not hc._skip_ask_ok(ask(ep=e + 1), head["account"], head["index"]))
    check("on: a question signed by another key gets no answer",
          not hc._skip_ask_ok(ask(key=lab.net.checkers[stranger]), head["account"], head["index"]))
    first = places[0]
    fq = {"head": head, "from": rep, "for": node, "epoch": e,
          "sig": rc.sk.sign(rep_skip_ask_msg(head, first, rep, node, e)).signature.hex()}
    check("on: a place after the struck one is not asked (only earlier places answer)",
          not lab.net.checkers[places[-1]]._skip_ask_ok(
              {"head": head, "from": rep, "for": node, "epoch": e,
               "sig": rc.sk.sign(rep_skip_ask_msg(head, places[-1], rep, node, e)).signature.hex()},
              head["account"], head["index"]) and lab.net.checkers[first]._skip_ask_ok(fq, head["account"], head["index"])
          if places.index(node) < len(places) - 1 else True)
    P.rep_skip_query = False
    check("on, then switched off: the same question gets no answer", not hc._skip_ask_ok(good, head["account"], head["index"]))

    P, lab, book, head, places, h, silent, A, out, _ = case(True, rot=True)
    check("on with key rotation: copy B is refused after an epoch change",
          out[0] == "refused" and "conflicting signature" in out[1],
          out[1] if out[0] == "refused" else "certified")
    P, lab, book, head, places, h, silent, A, out, _ = case(False, rot=True)
    check("off with key rotation: copy B certified, as before (control)", out[0] == "certified", out[0])

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed, {time.time() - t0:.0f} s")
    sys.exit(0 if all(RESULTS) else 1)

if __name__ == "__main__":
    main()
