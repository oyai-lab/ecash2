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
               strike=True, strike_verifier=True, strike_admit=True, strike_draw=20, strike_need=11, strike_gap=0.0,
               strike_window=0.0)
    L = Lab(P, seats=40, seed=31, stake=22_000_000_000)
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
    check("switches on, nothing struck: a payment takes its 19 messages and the payee's check passes", mix.count() == 19, mix.count())

    h = ws[0].head
    runner = outsider(h)
    link = net.seat(runner).key()
    alt = ps[0].prepare(ws[1].account, 2 * U, None, runner)
    ps[0]._put(pending=None)
    ws[0]._hbuilt = {}
    pl, vp = op.places(V, h, "sign"), op.places(V, h, "accept")
    quiet = vp[-2:]
    for s in quiet:
        net.seat(s).here = lambda b, link: b"\1"
    L.set_behavior(quiet, "silent")
    w0 = why(lambda: op.pay(net, ps[0], ws[1].account, U, runner=runner))
    check("two verifiers silent after the look: the runner stalls in round 3", w0 is not None and "round 3" in w0, w0)
    signed = [s for s in pl if L.net.checkers[s].mem.lookup(H("claim", h["account"], h["index"])) is not None]
    took = [s for s in vp if L.net.checkers[s].mem.lookup(H("vhead", h["account"], h["index"])) is not None]
    check("jammed: n signed (so it can't be given up), three of the four verifiers needed accepted",
          len(signed) >= P.n and len(took) == 3 and not set(took) & set(quiet), (len(signed), took))

    ask = op.peer_form(bytes.fromhex(ps[0].pending()["request"]))
    d0 = op.read_request(V, ask, link, "sign")
    acc = net.seat(took[0])._kept("accepted", d0["bd"])
    check("round 3's packet is at hand (kept by a verifier that accepted)", acc is not None)
    node = quiet[0]
    place = P.m + vp.index(node)
    toll = lambda i: {"id": f"t{i}", "amount": P.strike_toll}

    check("admission refuses a verifier case from the bare request (no signers shown)",
          *refuses(lambda: book.open_onepass_request(ask, link, node, place, toll(0), tier="verifier"), "does not hold"))
    check("admission refuses a verifier place named as a signer place",
          *refuses(lambda: book.open_onepass_request(acc, link, node, vp.index(node), toll(0), tier="verifier"), "verifier place"))
    check("admission refuses a seat that does not hold the verifier place named",
          *refuses(lambda: book.open_onepass_request(acc, link, quiet[1], place, toll(0), tier="verifier"), "verifier place"))
    P.strike_verifier = False
    w = why(lambda: book.open_onepass_request(acc, link, node, place, toll(0), tier="verifier"))
    P.strike_verifier = True
    check("admission refuses with Params.strike_verifier off", w is not None and "strike_verifier" in w, w)
    bad = bytearray(acc)
    bad[-80] ^= 1
    check("admission refuses a packet whose signers' statements do not hold",
          *refuses(lambda: book.open_onepass_request(bytes(bad), link, node, place, toll(0), tier="verifier"), "does not hold"))
    req = book.open_onepass_request(acc, link, node, place, toll(1), tier="verifier")
    book.publish_randomness(req)
    check("a verifier case draws on its own tier's cap", book.draws_left(head_digest(h), True) == P.strike_cap - 1 and
          book.draws_left(head_digest(h)) == P.strike_cap, (book.draws_left(head_digest(h), True), book.draws_left(head_digest(h))))

    def testify(req):
        t = {}
        for x in book.draw(req):
            try:
                t[x] = strike.witness(L.net, book, x, req, h)
            except (Silent, Refused):
                pass
        return t
    t = testify(req)
    check("the drawn witnesses testify 'no answer' for the silent verifier place", len(t) >= P.strike_need, len(t))

    check("step 3 refuses the signer form of the strike for a verifier place",
          *refuses(lambda: book.strike_onepass(req, ask, link, t), "strike_accept"))
    check("step 3 refuses the bare request in place of round 3's packet",
          *refuses(lambda: book.strike_onepass_accept(req, ask, link, t), "does not hold"))
    out = book.strike_onepass_accept(req, acc, link, t)
    st = d0["st"]
    check("struck: the slot is recorded paid for this body and statement; the silent verifier place is burned",
          book.paid.get(head_digest(h)) == d0["bd"] and book.st.get(head_digest(h)) == st and node in L.roster.tombstoned,
          out.get("node"))
    rep = book.replaced[node]
    check("the replacement holds no signer or verifier place of the head", rep not in pl and rep not in vp, rep)
    ref = op.ref_of(h)
    check("readers find the stand-in for the accept tier only, and only for this statement",
          set(op.stand_ins(V, ref, "accept", st)) == {node} and op.stand_ins(V, ref, "sign", st) == {} and
          op.stand_ins(V, ref, "accept", H("x")) == {})

    calls0 = net.calls.get("fill_accept", 0)
    pk, mix = op.carry_on(net, ps[0], then=[runner], again=True)
    check("asked again, the runner gets the replacement's acceptance and the receipt comes back", pk is not None)
    check("exactly one share came from a verifier's replacement", net.calls.get("fill_accept", 0) - calls0 == 1,
          net.calls.get("fill_accept", 0) - calls0)
    c = op.Credit(V, pk)
    got = c.check(V, ws[1])
    check("the payee's check passes: the payment is made and accepted", got is not None and got[0] == U, got and got[0])
    rec = c.rec
    named = op.named(V, ref, "accept", st, rec[96 + V.nb:])
    check("the receipt names four verifier places, the struck one among them, each once",
          len(named) == 4 and node in named and len(set(named)) == 4, named)

    alt_acc = acc[:4] + op.peer_form(alt) + acc[4 + len(ask):]
    check("the other body's packet fails on its signers (they signed this body only)",
          *refuses(lambda: net.seat(rep).fill_accept(alt_acc, link, node), "too few signers"))
    V.loose |= {"n_signers", "own_statements"}
    check("R: past its signers, the replacement still refuses another body of the same head",
          *refuses(lambda: net.seat(rep).fill_accept(alt_acc, link, node), "(R)"))
    L.set_behavior([quiet[1]], "honest")
    w1 = why(lambda: net.seat(quiet[1]).accept(alt_acc, link))
    check("O: past its signers, a verifier place of the slot that never accepted refuses the other body", w1 is not None and "(O)" in w1, w1)
    L.set_behavior([quiet[1]], "silent")
    V.loose -= {"n_signers", "own_statements"}
    stranger = next(s for s in sorted(L.net.checkers) if s not in pl and s not in vp and s != rep
                    and s not in L.roster.tombstoned)
    check("R: a seat that is not the replacement can't fill the verifier place",
          *refuses(lambda: net.seat(stranger).fill_accept(acc, link, node), "replacement"))
    check("R: the replacement can't fill a verifier place not struck",
          *refuses(lambda: net.seat(rep).fill_accept(acc, link, quiet[1]), "replacement"))
    check("a verifier of the head can't fill another verifier place",
          *refuses(lambda: net.seat(vp[0]).fill_accept(acc, link, node), "not a replacement"))
    check("the replacement can't fill a signer place through the verifier door",
          *refuses(lambda: net.seat(rep).fill_accept(acc, link, pl[0]), "not a replacement"))
    check("the replacement can't sign through the signer door for a verifier place (R at fill)",
          *refuses(lambda: net.seat(rep).fill(ask, link, node)))
    again = net.seat(rep).fill_accept(acc, link, node)
    check("D: asked again, the replacement gives the same kind of answer (one durable claim)", len(again) == 96)
    req2 = book.open_onepass_request(acc, link, quiet[1], P.m + vp.index(quiet[1]), toll(2), tier="verifier")
    book.publish_randomness(req2)
    L.set_behavior([quiet[1]], "silent")
    t2 = testify(req2)
    out2 = book.strike_onepass_accept(req2, acc, link, t2)
    check("a second verifier strike for the same body is taken (cap 2): two stand-ins now",
          set(op.stand_ins(V, ref, "accept", st)) == set(quiet), out2.get("node"))
    check("the receipt still holds with two stand-ins on record", op.receipt_ok(V, ref, st, rec))
    req3 = book.open_onepass_request(acc, link, vp[0], P.m, toll(3), tier="verifier")
    check("C per tier: a third verifier case in the slot is refused at the draw",
          *refuses(lambda: book.publish_randomness(req3), "cap"))
    P.strike_verifier = False
    off = op.receipt_ok(V, ref, st, rec)
    P.strike_verifier = True
    check("with Params.strike_verifier off the replacement's share is not counted: the receipt fails", off is False)
    check("with it on the receipt holds for any reader", op.receipt_ok(V, ref, st, rec) is True)
    check("the stand-in counts only for its statement: the receipt read as another statement fails",
          not op.receipt_ok(V, ref, H("other"), rec))

    L.set_behavior([quiet[1]], "honest")
    w2 = why(lambda: op.pay(net, ps[1], ws[0].account, U // 2, credit=c, runner=outsider(ws[1].head)))
    check("the payee spends the credit in its next payment", w2 is None, w2)

    book.close()
    b2 = strike.StrikeBook(P, L.roster, clock=clk, sleep=clk.sleep, path=path)
    check("step 1': a book reopened from its log keeps statement, ref and both verifier strikes, so the receipt still holds",
          b2.st == book.st and b2.op_slot == book.op_slot and b2.struck == book.struck and op.receipt_ok(V, ref, st, rec))

    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    ok = sum(o["pass"] for o in OUT)
    json.dump({"test": "onepass_strike_verifier_test", "passed": ok, "total": len(OUT), "seconds": round(time.time() - T0, 1),
               "checks": OUT}, open(os.path.join(R0, "results", "onepass_strike_verifier_test.json"), "w"), indent=1)
    print(f"{ok} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    return ok == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
