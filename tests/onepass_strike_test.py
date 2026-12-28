import json, os, sys, tempfile, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import core, onepass as op, strike
from ecash2.core import H, Lab, Params, Refused, Silent, Stall, head_digest

OUT, T0, U, FROM = [], time.time(), 1_000_000, 5
ERR = (*op.BAD, Silent, Stall)

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def why(f):
    try:
        f()
    except ERR as e:
        return str(getattr(e, "why", e)) or type(e).__name__
    return None

def refuses(f, tag=None):
    w = why(f)
    return (w is not None and (tag is None or tag in w)), w or "no refusal"

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d

def main():
    P = Params(n=5, m=7, v=5, u=4, hidden_amounts=True, compact_proofs=True, profile="coin", stage1_floor=None,
               call_timeout=600.0, query_timeout=300.0, batch_signatures=True, onepass_warm=0, onepass_from=FROM,
               strike=True, strike_draw=20, strike_need=11, strike_gap=0.0, strike_window=0.0)
    L = Lab(P, seats=40, seed=29, stake=22_000_000_000)
    clk = Clock()
    path = os.path.join(tempfile.mkdtemp(), "book.db")
    book = strike.StrikeBook(P, L.roster, clock=clk, sleep=clk.sleep, path=path)
    net = op.Net(L)
    V = net.V
    ws = [L.open_account(f"a{i}", 8 * U) for i in range(2)]
    ps = [op.Payer(net, w, ":memory:") for w in ws]
    L.tick(FROM)
    for p in ps:
        p.ready(p.w.pay([], []))
    for p in ps:
        p.check = lambda b, key: None

    def outsider(*heads):
        used = {s for h in heads for a in ("sign", "accept") for s in op.places(V, h, a)}
        return next(s for s in sorted(L.net.checkers) if s not in used and L.net.checkers[s].behavior != "silent")

    pk, mix = op.pay(net, ps[1], ws[0].account, U, runner=outsider(ws[1].head))
    c = op.Credit(V, pk)
    c.check(V, ws[0])
    check("switch on, nothing struck: a payment takes its 19 messages and the payee's check passes", mix.count() == 19, mix.count())

    h = ws[0].head
    runner = outsider(h)
    link = net.seat(runner).key()
    alt = ps[0].prepare(ws[1].account, 2 * U, None, runner)
    ps[0]._put(pending=None)
    ws[0]._hbuilt = {}
    pl = op.places(V, h, "sign")
    quiet = pl[-3:]
    for s in quiet:
        net.seat(s).here = lambda b, link: b"\1"
    L.set_behavior(quiet, "silent")
    w0 = why(lambda: op.pay(net, ps[0], ws[1].account, U, runner=runner))
    check("three signers silent after the look: the runner stalls in round 2", w0 is not None and "round 2" in w0, w0)
    signed = [s for s in pl if L.net.checkers[s].mem.lookup(H("claim", h["account"], h["index"])) is not None]
    check("jammed: four of seven signed, more than m - n = 2, so it can't be given up and can't be finished",
          len(signed) == 4 and set(signed) == set(pl) - set(quiet), signed)

    ask = op.peer_form(bytes.fromhex(ps[0].pending()["request"]))
    old, slot = book.onepass_slot(ask, link)
    check("the book reads the slot from the owner's request: the head's digest", slot == head_digest(old))
    node = quiet[0]

    def testify(req):
        t = {}
        for x in book.draw(req):
            try:
                t[x] = strike.witness(L.net, book, x, req, old)
            except (Silent, Refused):
                pass
        return t
    req = book.open_request(node, slot, pl.index(node))
    book.publish_randomness(req)
    t = testify(req)
    check("the drawn witnesses testify 'no answer' for the silent place", len(t) >= P.strike_need, len(t))

    bad = bytearray(ask)
    bad[-100] ^= 1
    check("book refuses: a request whose owner signature fails",
          *refuses(lambda: book.strike_onepass(req, bytes(bad), link, t), "does not hold"))
    check("book refuses: a link that is not the grant's runner",
          *refuses(lambda: book.strike_onepass(req, ask, net.seat(pl[0]).key(), t), "does not hold"))
    other = op.peer_form(ps[1].prepare(ws[0].account, U, None, outsider(ws[1].head)))
    check("book refuses: a request for another head than the case's slot",
          *refuses(lambda: book.strike_onepass(req, other, net.seat(outsider(ws[1].head)).key(), t), "another slot"))
    ps[1]._put(pending=None)
    ws[1]._hbuilt = {}

    out = book.strike_onepass(req, ask, link, t)
    bd = core.body_digest(old and op.read_request(V, ask, link, "sign")["body"])
    st = op.read_request(V, ask, link, "sign")["st"]
    check("struck: the slot is recorded paid for this body and statement; the silent place is burned",
          book.paid.get(slot) == bd and book.st.get(slot) == st and node in L.roster.tombstoned, out.get("node"))
    rep = book.replaced[node]
    check("the replacement holds no place of the head", rep not in pl and rep not in op.places(V, h, "accept"), rep)
    check("readers find the stand-in from the head's ref and the statement alone",
          set(op.stand_ins(V, op.ref_of(old), "sign", st)) == {node} and op.stand_ins(V, op.ref_of(old), "sign", H("x")) == {})

    calls0 = net.calls.get("fill", 0)
    pk, mix = op.carry_on(net, ps[0], then=[runner], again=True)
    check("asked again, the runner gets the replacement's share and the receipt comes back", pk is not None)
    check("exactly one share came from a replacement", net.calls.get("fill", 0) - calls0 == 1, net.calls.get("fill", 0) - calls0)
    c = op.Credit(V, pk)
    got = c.check(V, ws[1])
    check("the payee's check passes: the payment is made and accepted", got is not None and got[0] == U, got and got[0])
    rec = c.rec if hasattr(c, "rec") else None
    named = op.named(V, op.ref_of(old), "sign", st, rec[:96 + V.nb]) if rec else []
    check("the receipt names five signer places, the struck one among them, each once",
          len(named) == 5 and node in named and len(set(named)) == 5, named)

    full = ask
    check("R: the replacement refuses another body of the same head (O at the claim, R at the book)",
          *refuses(lambda: net.seat(rep).fill(op.peer_form(alt), link, node)))
    stranger = next(s for s in sorted(L.net.checkers) if s not in pl and s != rep and s not in L.roster.tombstoned
                    and s not in op.places(V, h, "accept"))
    check("R: a seat that is not the replacement can't fill the place",
          *refuses(lambda: net.seat(stranger).fill(full, link, node), "replacement"))
    check("R: the replacement can't fill a place not struck",
          *refuses(lambda: net.seat(rep).fill(full, link, quiet[1]), "replacement"))
    check("a place of the head can't fill another place",
          *refuses(lambda: net.seat(pl[0]).fill(full, link, node), "not a replacement"))
    again = net.seat(rep).fill(full, link, node)
    check("D: asked again, the replacement gives the same answer (one durable claim)", len(again) == 169)
    check("an honest place that signed refuses the other body", *refuses(lambda: net.seat(pl[0]).sign(op.peer_form(alt), link)))
    L.set_behavior([quiet[1]], "honest")
    w1 = why(lambda: net.seat(quiet[1]).sign(op.peer_form(alt), link))
    check("a place of the slot that never signed refuses the other body too", w1 is not None, w1)
    req2 = book.open_request(quiet[1], slot, pl.index(quiet[1]))
    book.publish_randomness(req2)
    L.set_behavior([quiet[1]], "silent")
    t2 = testify(req2)
    check("O at the book: a second strike in the slot for another body is refused",
          *refuses(lambda: book.strike_onepass(req2, op.peer_form(alt), link, t2), "another body (O)"))
    out2 = book.strike_onepass(req2, ask, link, t2)
    check("a second strike for the same body is taken (cap 2): two stand-ins now",
          set(op.stand_ins(V, op.ref_of(old), "sign", st)) == {node, quiet[1]}, out2.get("node"))
    check("the receipt still holds with two stand-ins on record (each tried both ways)", op.receipt_ok(V, op.ref_of(old), st, rec))
    req3 = book.open_request(quiet[2], slot, pl.index(quiet[2]))
    check("C: a third case in the slot is refused at the draw", *refuses(lambda: book.publish_randomness(req3), "cap"))
    P.strike = False
    off = op.receipt_ok(V, op.ref_of(old), st, rec)
    P.strike = True
    check("with the strike switch off the replacement's share is not counted: the receipt fails", off is False)
    check("with it on the receipt holds for any reader", op.receipt_ok(V, op.ref_of(old), st, rec) is True)
    forged = bytearray(rec)
    forged[0] ^= 1
    check("a joined signature changed by one bit does not hold", not op.receipt_ok(V, op.ref_of(old), st, bytes(forged)))
    check("the stand-in counts only for its statement: the receipt read as another statement fails",
          not op.receipt_ok(V, op.ref_of(old), H("other"), rec))

    for s in quiet[1:]:
        L.set_behavior([s], "honest")
    w2 = why(lambda: op.pay(net, ps[1], ws[0].account, U // 2, credit=c, runner=outsider(ws[1].head)))
    check("the payee spends the credit in its next payment (the receipt counts as round 1's proof)", w2 is None, w2)

    book.close()
    b2 = strike.StrikeBook(P, L.roster, clock=clk, sleep=clk.sleep, path=path)
    check("step 1': a book reopened from its log has the statement and the ref of the slot, so the receipt still holds",
          b2.st == book.st and b2.op_slot == book.op_slot and op.receipt_ok(V, op.ref_of(old), st, rec))

    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    ok = sum(o["pass"] for o in OUT)
    json.dump({"test": "onepass_strike_test", "passed": ok, "total": len(OUT), "seconds": round(time.time() - T0, 1),
               "checks": OUT}, open(os.path.join(R0, "results", "onepass_strike_test.json"), "w"), indent=1)
    print(f"{ok} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    return ok == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
