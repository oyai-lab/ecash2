import copy, json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import ring as rg, strike
from ecash2.core import H, Lab, Params, Refused, Silent, canon, head_digest, ring_cert_ok, signer_places

OUT, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refuses(f, tag=None):
    try:
        f()
    except (Refused, Silent) as e:
        return (tag is None or tag in str(e)), str(e)
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    return False, "no refusal"

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d

def build(P, L, heads, owners, amounts, deadline=10 ** 6):
    k = len(heads)
    wires = [rg.post_pending_open(heads[i], [(heads[(i + 1) % k]["account"], amounts[i])], deadline) for i in range(k)]
    ring = {"wires": wires, "links": [[[i, 0], (i + 1) % k, ""] for i in range(k)]}
    bodies, vals = [], []
    for i, h in enumerate(heads):
        places = signer_places(P, L.roster, h)
        extra = {"epoch": h["epoch"], "roster": L.roster.digest(h["epoch"]), "places": H("places", canon(places)).hex()}
        b, v = rg.ring_body_open(P, ring, i, h, extra=extra)
        bodies.append(b)
        vals.append(v)
    ring["auth"] = [rg.authorize(o, b) for o, b in zip(owners, bodies)]
    return ring, bodies, vals

def collect(L, P, ring, bodies, vals, i, prev):
    got = {}
    for s in signer_places(P, L.roster, bodies[i]["old_head"]):
        try:
            got[s] = L.net.checkers[s].sign_ring(ring, bodies, vals, i, prev=prev)
        except (Silent, Refused):
            pass
    return got

def testify(L, book, req, head):
    t = {}
    for w in book.draw(req):
        try:
            t[w] = strike.witness(L.net, book, w, req, head)
        except (Silent, Refused):
            pass
    return t

def main():
    P = Params(n=5, m=7, v=5, u=4, strike=True, strike_draw=20, strike_need=11, strike_gap=0.0, strike_window=0.0)
    P.ring_settle = True
    L = Lab(P, seats=40, seed=23)
    clk = Clock()
    book = strike.StrikeBook(P, L.roster, clock=clk, sleep=clk.sleep)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    heads, owners, prevs = [w.head for w in ws], [w.owner for w in ws], [w.last for w in ws]
    ring, bodies, vals = build(P, L, heads, owners, [500 * D] * 3)
    check("the open ring of three $500 wires holds", rg.check_ring(P, ring, bodies, vals, L.roster.current()) is None)

    pa = signer_places(P, L.roster, heads[0])
    others = set(signer_places(P, L.roster, heads[1])) | set(signer_places(P, L.roster, heads[2]))
    quiet = [s for s in pa if s not in others][-3:]
    check("three of alice's places can be silenced without touching bob's or carol's", len(quiet) == 3, quiet)
    L.set_behavior(quiet, "silent")

    sigs = [collect(L, P, ring, bodies, vals, i, prevs[i]) for i in range(3)]
    check("bob's and carol's draws sign in full; alice's gets four of seven", [len(x) for x in sigs] == [4, 7, 7],
          [len(x) for x in sigs])
    why = ring_cert_ok(P, L.roster, ring, bodies, sigs, prevs)
    check("stuck: the ring certificate is one short on alice's slot", why is not None and "only 4" in why, why)

    node = quiet[0]
    slot = head_digest(heads[0])
    req = book.open_request(node, slot, pa.index(node))
    book.publish_randomness(req)
    t = testify(L, book, req, heads[0])
    check("the drawn witnesses testify 'no answer' for the silent place", len(t) >= P.strike_need, len(t))
    bad = copy.deepcopy(ring)
    bad["auth"][0] = bad["auth"][1]
    check("strike refused: a ring that does not hold (K6)",
          *refuses(lambda: book.strike_ring(req, bad, bodies, vals, 0, prevs[0], t), "does not hold"))
    check("strike refused: the head not shown certified (R5)",
          *refuses(lambda: book.strike_ring(req, ring, bodies, vals, 0, None, t), "R5"))
    check("strike refused: another wire's head than the request's slot",
          *refuses(lambda: book.strike_ring(req, ring, bodies, vals, 1, prevs[1], t), "another slot"))

    out = book.strike_ring(req, ring, bodies, vals, 0, prevs[0], t)
    dg = rg.ring_digest(ring, bodies)
    check("struck: the roster records alice's slot paid for the ring's digest and burns the silent place",
          book.paid.get(slot) == dg and node in L.roster.tombstoned, out.get("node"))
    rep = book.replaced[node]
    check("the replacement holds no place of alice's head", rep not in pa and rep not in quiet, rep)

    ring2, bodies2, vals2 = build(P, L, heads, owners, [400 * D] * 3)
    check("O/R: the replacement refuses another ring in the slot",
          *refuses(lambda: L.net.checkers[rep].sign_ring(ring2, bodies2, vals2, 0, prev=prevs[0], for_node=node),
                   "recorded paid for another body"))
    stranger = next(s for s in L.net.checkers if s not in pa and s != rep and s not in L.roster.tombstoned)
    check("R: a seat that is not the replacement cannot sign for the struck place",
          *refuses(lambda: L.net.checkers[stranger].sign_ring(ring, bodies, vals, 0, prev=prevs[0], for_node=node),
                   "not this node's replacement"))
    check("R: the replacement cannot sign for a place not struck",
          *refuses(lambda: L.net.checkers[rep].sign_ring(ring, bodies, vals, 0, prev=prevs[0], for_node=quiet[1]),
                   "not struck"))
    honest = next(s for s in pa if s not in quiet)
    pw = dict(ring["wires"][0], head=heads[0])
    check("O: an honest place of alice's slot refuses the lapse once the ring is recorded paid",
          *refuses(lambda: L.net.checkers[honest].sign_lapse(pw, 10 ** 7), "strike"))

    filled = strike.fill_ring(L.net, book, ring, bodies, vals, 0, prevs[0], sigs[0])
    check("the replacement signs the recorded ring for the struck place", filled == {node: rep}, filled)
    why = ring_cert_ok(P, L.roster, ring, bodies, sigs, prevs)
    check("unstuck: the ring certificate now checks (four places and one replacement on alice's slot)", why is None, why)
    P0 = copy.deepcopy(P)
    P0.strike = False
    why = ring_cert_ok(P0, L.roster, ring, bodies, sigs, prevs)
    check("strike switch off: the replacement is not counted", why is not None and "only 4" in why, why)
    s2 = [dict(x) for x in sigs]
    s2[0][rep] = dict(s2[0][rep], sig="00" * 64)
    why = ring_cert_ok(P, L.roster, ring, bodies, s2, prevs)
    check("a replacement's entry that does not verify is not counted", why is not None and "only 4" in why, why)
    why = L.roster.record_ring(P, ring, bodies, vals, sigs, prevs)
    check("the consortium records the ring; its three ring credits are consumed", why is None and
          len(L.roster.ring_consumed) == 3, why)

    P2 = Params(n=5, m=7, v=5, u=4, strike=True, strike_admit=True, strike_draw=20, strike_need=11, strike_gap=0.0,
                strike_window=0.0)
    P2.ring_settle = True
    L2 = Lab(P2, seats=40, seed=29)
    clk2 = Clock()
    book2 = strike.StrikeBook(P2, L2.roster, clock=clk2, sleep=clk2.sleep)
    w2 = [L2.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    h2, o2, p2 = [w.head for w in w2], [w.owner for w in w2], [w.last for w in w2]
    r2, b2, v2 = build(P2, L2, h2, o2, [500 * D] * 3)
    pa2 = signer_places(P2, L2.roster, h2[0])
    toll = {"id": "t1", "amount": P2.strike_toll}
    check("strike_admit: a bare case is refused", *refuses(lambda: book2.open_request(pa2[0], head_digest(h2[0]), 0),
                                                         "certificate"))
    b2bad = copy.deepcopy(r2)
    b2bad["auth"][0] = b2bad["auth"][2]
    check("strike_admit: a ring case without the owner's authorization is refused",
          *refuses(lambda: book2.open_ring_request(b2bad, b2, v2, 0, p2[0], pa2[0], 0, toll), "K6"))
    check("strike_admit: a ring case naming a node not at that place is refused",
          *refuses(lambda: book2.open_ring_request(r2, b2, v2, 0, p2[0], pa2[1], 0, toll), "does not hold"))
    rq = book2.open_ring_request(r2, b2, v2, 0, p2[0], pa2[0], 0, toll)
    check("strike_admit: a ring case from the ring itself is admitted", isinstance(rq, bytes))

    check("timing", True, f"{time.time() - T0:.1f} s")
    npass = sum(r["pass"] for r in OUT)
    print(f"\n{npass} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    json.dump({"pass": npass, "of": len(OUT), "checks": OUT},
              open(os.path.join(R0, "results", "ring_strike_test.json"), "w"), indent=1)
    return npass == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
