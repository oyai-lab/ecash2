import json
import os
import sys
import time

R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import ring as rg, strike
from ecash2.core import (H, Lab, Params, Refused, Silent, acceptance_ok, canon, head_digest, key_epoch,
                         ring_cert_ok, ring_slot_digest, seat_signed, sig_msg, signer_places, sigs_ok,
                         valid_signers, verifier_places)

OUT, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def verifies(vk, msg, sig):
    try:
        vk.verify(msg, sig)
        return True
    except Exception:
        return False

class TickClock:

    def __init__(self, lab=None):
        self.t, self.lab, self.ticks = 1000.0, lab, 0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d
        if self.lab is not None and self.ticks == 0:
            self.lab.tick()
            self.ticks += 1

def quiet(lab, w, k):
    places = signer_places(lab.P, lab.roster, w.head)
    vps = set(verifier_places(lab.P, lab.roster, w.head))
    pick = [s for s in places if s not in vps][-k:]
    lab.set_behavior(pick, "silent")
    return pick

def pay_part(rot):
    tag = "on" if rot else "off"
    P = Params(n=50, m=54, v=17, u=15, strike=True, strike_draw=120, strike_need=61, strike_gap=0.0,
               key_rotation=rot)
    lab = Lab(P, seats=300, seed=7, stake=200_000 * D)
    clk = TickClock(lab)
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep)
    shop = lab.open_account("shop", 0)
    w = lab.open_account("a1", 1_000_000)
    lab.tick()
    R = lab.roster
    e_build = R.current()
    silent = quiet(lab, w, 5)
    try:
        cert, got = strike.pay(w, book, [{"payee": shop.account, "amount": 10_000}])
        err = None
    except Exception as x:
        cert, got, err = None, {}, repr(x)
    check(f"A[{tag}]: an epoch of time passes inside the ping window", clk.ticks == 1 and R.current() >= e_build + 2,
          f"built in {e_build}, now {R.current()}")
    check(f"A[{tag}]: the stalled payment is filled by one strike", err is None and list(got) == [silent[0]],
          err or got)
    if cert is None:
        return
    node, rep = silent[0], got[silent[0]]
    re = book.rep_epoch[node]
    check(f"A[{tag}]: the certificate checks with the replacement counted, and is accepted",
          sigs_ok(P, R, cert) is None and node in valid_signers(P, R, cert) and acceptance_ok(P, R, cert) is None,
          sigs_ok(P, R, cert) or acceptance_ok(P, R, cert))
    s = cert.sigs[rep]
    m = sig_msg(cert.digest(), rep, s["serial"])
    ke = key_epoch(P, R, cert.body)
    check(f"A[{tag}]: the replacement signed with its key of the epoch after the burn (rep_epoch {re})",
          verifies(R.key(re, rep), m, bytes.fromhex(s["sig"])))
    if rot:
        check("A[on]: that key is not the replacement's key of the payment's key epoch, which is not counted for it",
              R.key(re, rep).encode() != R.key(ke, rep).encode() and
              not verifies(R.key(ke, rep), m, bytes.fromhex(s["sig"])), f"ke {ke}, rep_epoch {re}")
    try:
        c2, _ = strike.pay(w, book, [{"payee": shop.account, "amount": 5_000}])
        nxt = sigs_ok(P, R, c2) is None and getattr(w, "accept_error", None) is None
        d = ""
    except Exception as x:
        nxt, d = False, repr(x)
    check(f"A[{tag}]: the next payment from the new head goes through", nxt, d)

def answer_part():

    P = Params(n=50, m=54, v=17, u=15, strike=True, strike_draw=120, strike_need=61, strike_gap=0.0,
               key_rotation=True)
    lab = Lab(P, seats=300, seed=9, stake=200_000 * D)
    clk = TickClock(None)
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep)
    w = lab.open_account("a1", 1_000_000)
    lab.tick()
    head = w.head
    node = signer_places(P, lab.roster, head)[0]
    req = book.open_request(node, head_digest(head), 0)
    e_req = book.requests[req]["epoch"]
    clk.sleep(P.strike_window)
    lab.tick()
    book.publish_randomness(req)
    w0 = book.draw(req)[0]
    try:
        strike.witness(lab.net, book, w0, req, head)
        ok, d = False, "the witness testified"
    except Refused as x:
        ok, d = "answered" in str(x), str(x)
    check("B: the request's key epoch is the epoch it was opened in", e_req == lab.roster.current() - 1, e_req)
    check("B: the honest node's answer, under its key of that epoch, voids the request (A) after a rotation",
          ok and book.requests[req]["voided"], d)
    check("B: the node's present key differs from the request's", lab.roster.key(e_req, node).encode() !=
          lab.roster.key(lab.roster.current(), node).encode())
    lab.tick()
    req2 = book.open_request(node, head_digest(head), 0)
    clk.sleep(P.strike_window)
    lab.tick()
    lab.tick()
    book.publish_randomness(req2)
    try:
        strike.witness(lab.net, book, book.draw(req2)[0], req2, head)
        ok, d = False, "testified"
    except Silent as x:
        ok, d = True, str(x)
    except Refused as x:
        ok, d = False, str(x)
    check("B: two epochs on, a witness's key of the request's epoch is retired: it cannot testify (the case is reopened)",
          ok, d)
    try:
        book.strike(req2, b"\x00" * 32, {})
        ok, d = False, "struck"
    except Refused as x:
        ok, d = "past their two epochs" in str(x), str(x)
    check("B: and the roster refuses a strike on testimony under keys past their two epochs (a kept old key forges none)",
          ok, d)

def build_ring(P, L, heads, owners, amounts, ne):
    k = len(heads)
    wires = [rg.post_pending_open(heads[i], [(heads[(i + 1) % k]["account"], amounts[i])], ne, epoch=ne)
             for i in range(k)]
    ring = {"wires": wires, "links": [[[i, 0], (i + 1) % k, ""] for i in range(k)]}
    bodies, vals = [], []
    for i, h in enumerate(heads):
        places = signer_places(P, L.roster, h)
        extra = {"epoch": h["epoch"], "roster": L.roster.digest(h["epoch"]), "places": H("places", canon(places)).hex()}
        b, v = rg.ring_body_open(P, ring, i, h, new_epoch=ne, extra=extra)
        bodies.append(b)
        vals.append(v)
    ring["auth"] = [rg.authorize(o, b) for o, b in zip(owners, bodies)]
    return ring, bodies, vals

def collect_ring(L, P, ring, bodies, vals, i, prev):
    got = {}
    for s in signer_places(P, L.roster, bodies[i]["old_head"]):
        try:
            got[s] = L.net.checkers[s].sign_ring(ring, bodies, vals, i, prev=prev)
        except (Silent, Refused):
            pass
    return got

def ring_part():
    P = Params(n=5, m=7, v=5, u=4, strike=True, strike_draw=20, strike_need=11, strike_gap=0.0, strike_window=0.0,
               key_rotation=True)
    P.ring_settle = True
    L = Lab(P, seats=40, seed=23, stake=200_000 * D)
    clk = TickClock(None)
    book = strike.StrikeBook(P, L.roster, clock=clk, sleep=clk.sleep)
    ws = [L.open_account(n, 10 * D) for n in ("alice", "bob", "carol")]
    heads, owners, prevs = [w.head for w in ws], [w.owner for w in ws], [w.last for w in ws]
    L.tick(2)
    R = L.roster
    ne = R.current()
    ring, bodies, vals = build_ring(P, L, heads, owners, [500 * D] * 3, ne)
    check("C: the open ring of three $500 wires holds, its bodies naming the present epoch",
          rg.check_ring(P, ring, bodies, vals, ne) is None and all(key_epoch(P, R, b) == ne for b in bodies))
    ok, d = ring_mixed_refused(P, L, ring, bodies, owners, prevs, ne)
    check("C: a ring whose bodies name two key epochs is refused at a place (one ring, one key epoch)", ok, d)
    pa = signer_places(P, R, heads[0])
    others = set(signer_places(P, R, heads[1])) | set(signer_places(P, R, heads[2]))
    q = [s for s in pa if s not in others][-3:]
    L.set_behavior(q, "silent")
    sigs = [collect_ring(L, P, ring, bodies, vals, i, prevs[i]) for i in range(3)]
    check("C: every live place signs its wire's slot two rotations after the heads were made",
          [len(x) for x in sigs] == [4, 7, 7], [len(x) for x in sigs])
    dg = rg.ring_digest(ring, bodies)
    s0 = next(iter(sigs[1]))
    x = sigs[1][s0]
    sd = ring_slot_digest(P, R, heads[1], dg)
    m = seat_signed(sd, s0, x["serial"], bytes.fromhex(x["sig"]))
    check("C: a place signs the ring under its key of the body's key epoch, not of the head's epoch",
          verifies(R.key(ne, s0), m[0], m[1]) and not verifies(R.key(heads[1]["epoch"], s0), m[0], m[1]),
          f"head epoch {heads[1]['epoch']}, key epoch {ne}")
    why = ring_cert_ok(P, R, ring, bodies, sigs, prevs)
    check("C: stuck on alice's slot (four of five)", why is not None and "only 4" in why, why)

    node = q[0]
    slot = head_digest(heads[0])
    req = book.open_request(node, slot, pa.index(node))
    book.publish_randomness(req)
    t = {}
    for w in book.draw(req):
        try:
            t[w] = strike.witness(L.net, book, w, req, heads[0])
        except (Silent, Refused):
            pass
    book.strike_ring(req, ring, bodies, vals, 0, prevs[0], t)
    rep = book.replaced[node]
    filled = strike.fill_ring(L.net, book, ring, bodies, vals, 0, prevs[0], sigs[0])
    check("C: the strike's replacement signs the recorded ring for the struck place", filled == {node: rep}, filled)
    why = ring_cert_ok(P, R, ring, bodies, sigs, prevs)
    check("C: the ring certificate now checks under rotation", why is None, why)
    y = sigs[0][rep]
    m = seat_signed(ring_slot_digest(P, R, heads[0], dg), rep, y["serial"], bytes.fromhex(y["sig"]))
    check("C: the replacement's ring signature is under its key of the epoch after the burn",
          verifies(R.key(book.rep_epoch[node], rep), m[0], m[1]))

def ring_mixed_refused(P, L, ring, bodies, owners, prevs, ne):

    heads = [b["old_head"] for b in bodies]
    nes = [ne, ne - 1, ne]
    r2 = {"wires": ring["wires"], "links": ring["links"]}
    bs, vs = [], []
    for i, h in enumerate(heads):
        places = signer_places(P, L.roster, h)
        extra = {"epoch": h["epoch"], "roster": L.roster.digest(h["epoch"]), "places": H("places", canon(places)).hex()}
        b, v = rg.ring_body_open(P, r2, i, h, new_epoch=nes[i], extra=extra)
        bs.append(b)
        vs.append(v)
    r2["auth"] = [rg.authorize(o, b) for o, b in zip(owners, bs)]
    for seat in signer_places(P, L.roster, heads[2]):
        try:
            L.net.checkers[seat].sign_ring(r2, bs, vs, 2, prev=prevs[2])
            return False, f"{seat} signed it"
        except Silent:
            continue
        except Refused as x:
            return "one key epoch" in str(x), str(x)
    return False, "no live place"

def main():
    pay_part(False)
    pay_part(True)
    answer_part()
    ring_part()
    check("timing", True, f"{time.time() - T0:.1f} s")
    npass = sum(r["pass"] for r in OUT)
    print(f"\n{npass} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    json.dump({"pass": npass, "of": len(OUT), "checks": OUT},
              open(os.path.join(R0, "results", "key_rotation_strike_test.json"), "w"), indent=1)
    return npass == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
