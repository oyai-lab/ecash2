import copy, json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import ring as rg
from ecash2.core import H, Lab, Params, Refused, canon, genesis_head, signer_places

OUT, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refuses(f, tag=None):
    try:
        f()
    except Refused as e:
        return (tag is None or tag in str(e)), str(e)
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    return False, "no refusal"

def lab(rule=True):
    P = Params(n=5, m=7, v=5, u=4)
    P.ring_settle = True
    P.fixes["ring_prev"] = rule
    L = Lab(P, seats=30, seed=17)
    return P, L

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

def sign_wire(P, L, ring, bodies, vals, i, prev):
    return {s: L.net.checkers[s].sign_ring(ring, bodies, vals, i, prev=prev)
            for s in signer_places(P, L.roster, bodies[i]["old_head"])}

def main():
    P, L = lab()
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    heads, owners, prevs = [w.head for w in ws], [w.owner for w in ws], [w.last for w in ws]
    check("each account's head is the new head of the certificate that made it",
          all(p.body["new_head"] == h for p, h in zip(prevs, heads)))
    ring, bodies, vals = build(P, L, heads, owners, [500 * D] * 3)
    why = rg.check_ring(P, ring, bodies, vals, L.roster.current())
    check("the open ring of three $500 wires holds (K1 to K6)", why is None, why)

    def at_place0(prev, r=None, b=None, i=0):
        rr, bb = r or ring, b or bodies
        s = signer_places(P, L.roster, bb[i]["old_head"])[0]
        return lambda: L.net.checkers[s].sign_ring(rr, bb, vals, i, prev=prev)

    check("R5: no certificate shown -> refused", *refuses(at_place0(None), "R5"))
    check("R5: another account's certificate -> refused", *refuses(at_place0(prevs[1]), "R5"))
    forged = copy.deepcopy(prevs[0])
    forged.body["new_head"]["balance"] = 1_000 * D
    check("R5: the certificate with its new balance changed -> refused", *refuses(at_place0(forged), "R5"))

    fat = dict(heads[0], balance=1_000 * D)
    rf, bf, vf = build(P, L, [fat] + heads[1:], owners, [990 * D, 500 * D, 500 * D])
    check("the inflated ring passes K1 to K6 alone (the gap R5 closes)",
          rg.check_ring(P, rf, bf, vf, L.roster.current()) is None)
    check("R5: alice's $1,000 head shown with her real certificate ($10) -> refused",
          *refuses(at_place0(prevs[0], rf, bf), "R5"))
    check("R5: ... and with the certificate's balance raised to match -> refused (its signatures fail)",
          *refuses(at_place0(forged, rf, bf), "R5"))

    P0, L0 = lab(rule=False)
    w0 = [L0.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    h0 = [w.head for w in w0]
    r0, b0, v0 = build(P0, L0, [dict(h0[0], balance=1_000 * D)] + h0[1:], [w.owner for w in w0],
                       [990 * D, 500 * D, 500 * D])
    try:
        got = sign_wire(P0, L0, r0, b0, v0, 0, None)
        check("rule off: the seats sign alice's $1,000 ring body though she holds $10 (the attack)",
              len(got) == P0.m, len(got))
    except Refused as e:
        check("rule off: the seats sign alice's $1,000 ring body though she holds $10 (the attack)", False, e)

    g = genesis_head(heads[0]["account"], heads[0]["epoch"], heads[0]["beacon"])

    rg_, bg, vg = build(P, L, [g] + heads[1:], owners, [1 * D, 1 * D, 2 * D])
    check("R5: a ring body spending an opening -> refused", *refuses(at_place0(None, rg_, bg), "opening"))

    t0 = time.time()
    sigs = [sign_wire(P, L, ring, bodies, vals, i, prevs[i]) for i in range(3)]
    t_sign = time.time() - t0
    check("every place of every wire's draw signs, each shown its head's certificate",
          all(len(x) == P.m for x in sigs), [len(x) for x in sigs])
    why = L.roster.record_ring(P, ring, bodies, vals, sigs)
    check("R5 at the consortium: a ring certificate without the predecessors is not recorded",
          why is not None and "R5" in why, why)
    why = L.roster.record_ring(P, ring, bodies, vals, sigs, [prevs[0], prevs[0], prevs[2]])
    check("R5 at the consortium: a wrong predecessor is not recorded", why is not None and "R5" in why, why)
    why = L.roster.record_ring(P, ring, bodies, vals, sigs, prevs)
    check("the consortium records the ring with its three predecessors", why is None and
          len(L.roster.ring_consumed) == 3, why)

    P2, L2 = lab()
    w2 = [L2.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    old, oldprev = w2[0].head, w2[0].last
    w2[0].pay([{"payee": w2[1].account, "amount": 1 * D}])
    r2, b2, v2 = build(P2, L2, [old] + [w.head for w in w2[1:]], [w.owner for w in w2], [500 * D] * 3)
    places = signer_places(P2, L2.roster, old)
    refusals = 0
    for s in places:
        try:
            L2.net.checkers[s].sign_ring(r2, b2, v2, 0, prev=oldprev)
        except Refused:
            refusals += 1
    check("a head already spent by a payment: the places that signed it refuse the ring (n of m cannot be had)",
          refusals >= P2.m - P2.n + 1, f"{refusals} of {P2.m} refuse")

    check("timing", True, f"{sum(len(x) for x in sigs)} ring signatures with predecessors checked {t_sign:.1f} s")
    npass = sum(r["pass"] for r in OUT)
    print(f"\n{npass} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    json.dump({"pass": npass, "of": len(OUT), "checks": OUT, "sign_s": t_sign},
              open(os.path.join(R0, "results", "ring_prev_test.json"), "w"), indent=1)
    return npass == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
