import json, os, sys, tempfile, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import core, onepass as op, strike
from ecash2.core import H, Lab, Params, Refused, Silent, Stall

OUT, T0, U, FROM = [], time.time(), 1_000_000, 5
ERR = (*op.BAD, Silent, Stall)

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def why(f):
    try:
        f()
    except ERR as e:
        if os.environ.get("TB"):
            import traceback; traceback.print_exc()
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

    def hush(seats):

        for s in seats:
            net.seat(s).here = lambda b, link: b"\1"
            net.seat(s).use = lambda b, link, s=s: (_ for _ in ()).throw(Silent(s))

    def unhush(seats):
        for s in seats:
            net.seat(s).__dict__.pop("use", None)

    def outsider(*heads):
        used = {s for h in heads for a in ("sign", "accept") for s in op.places(V, h, a)}
        return next(s for s in sorted(L.net.checkers) if s not in used and L.net.checkers[s].behavior != "silent")

    paid_by = dict(ws[1].head)
    pk, mix = op.pay(net, ps[1], ws[0].account, U, runner=outsider(ws[1].head))
    c = op.Credit(V, pk)
    check("switches on, nothing struck: a payment takes its 19 messages and the payee's check passes",
          mix.count() == 19 and c.check(V, ws[0]) is not None, mix.count())

    h = ws[0].head
    cref = op.ref_of(paid_by)
    cp, ap = op.places(V, cref, "consume"), op.places(V, cref, "approve")
    own = set(op.places(V, h, "sign")) | set(op.places(V, h, "accept"))
    qc = sorted(cp, key=lambda s: s in own)[:3]
    qa = sorted(ap, key=lambda s: s in own)[:2]
    check("lab: three consume and two approve places of the credit's head to silence", len(qc) == 3 and len(qa) == 2, (qc, qa))
    runner = outsider(h, cref)
    link = net.seat(runner).key()
    alt = ps[0].prepare(ws[1].account, 2 * U, c, runner)
    ps[0]._put(pending=None)
    ws[0]._hbuilt = {}
    plain = ps[0].prepare(ws[1].account, 2 * U, None, runner)
    ps[0]._put(pending=None)
    ws[0]._hbuilt = {}
    hush(qc + qa)
    w0 = why(lambda: op.pay(net, ps[0], ws[1].account, U, credit=c, runner=runner))
    check("three consume places silent after the look: the runner stalls in round 1", w0 is not None and "round 1" in w0, w0)
    ask = op.peer_form(bytes.fromhex(ps[0].pending()["request"]))
    d0 = op.read_request(V, ask, link, "sign")
    nul, acc = d0["credit"]["nul"], h["account"]
    slot = core.strike_use_slot(nul, acc)
    signed = [s for s in op.places(V, h, "sign") if L.net.checkers[s].mem.lookup(H("claim", h["account"], h["index"])) is not None]
    check("nothing of the paying head is signed yet (round 2 never began)", signed == [], signed)
    toll = lambda i: {"id": f"t{i}", "amount": P.strike_toll}
    nc, na = qc[0], qa[0]
    pc, pa = cp.index(nc), P.m + ap.index(na)

    check("admission refuses a payment that uses no credit",
          *refuses(lambda: book.open_onepass_use(op.peer_form(plain), link, nc, pc, toll(0)), "no credit"))
    check("admission refuses a seat that does not hold the place named",
          *refuses(lambda: book.open_onepass_use(ask, link, qc[1], pc, toll(0)), "place"))
    check("admission refuses an approve place named as a consume place",
          *refuses(lambda: book.open_onepass_use(ask, link, na, ap.index(na), toll(0)), "place"))
    P.strike_verifier = False
    w = why(lambda: book.open_onepass_use(ask, link, na, pa, toll(0)))
    P.strike_verifier = True
    check("admission refuses an approve place with Params.strike_verifier off", w is not None and "strike_verifier" in w, w)
    bad = bytearray(ask)
    bad[-100] ^= 1
    check("admission refuses a request whose owner's signatures fail",
          *refuses(lambda: book.open_onepass_use(bytes(bad), link, nc, pc, toll(0)), "does not hold"))
    check("admission refuses a toll too small",
          *refuses(lambda: book.open_onepass_use(ask, link, nc, pc, {"id": "t0", "amount": P.strike_toll - 1}), "toll"))
    rc = book.open_onepass_use(ask, link, nc, pc, toll(1))
    ra = book.open_onepass_use(ask, link, na, pa, toll(2))
    book.publish_randomness(rc)
    book.publish_randomness(ra)
    check("each tier draws on its own cap in the credit's use slot",
          book.draws_left(slot) == P.strike_cap - 1 and book.draws_left(slot, True) == P.strike_cap - 1,
          (book.draws_left(slot), book.draws_left(slot, True)))

    def testify(req):
        node = book.requests[req]["node"]
        L.set_behavior([node], "silent")
        t = {}
        for x in book.draw(req):
            try:
                t[x] = strike.witness(L.net, book, x, req, cref)
            except (Silent, Refused):
                pass
        L.set_behavior([node], "honest")
        return t
    tc, ta = testify(rc), testify(ra)
    check("the drawn witnesses testify 'no answer' for both silent seats", len(tc) >= P.strike_need and len(ta) >= P.strike_need,
          (len(tc), len(ta)))

    check("step 3 refuses the head's form of the strike for a credit's seat",
          *refuses(lambda: book.strike_onepass(rc, ask, link, tc), "another slot"))
    out = book.strike_onepass_use(rc, ask, link, tc)
    st = op.use_of(d0)
    check("struck: the credit's use slot is recorded paid for this payment's binding and statement; the seat is burned",
          book.paid.get(slot) == d0["binding"] and book.st.get(slot) == st and nc in L.roster.tombstoned, out.get("node"))
    check("O: the approve case can't record the slot paid for another payment of the same credit",
          *refuses(lambda: book.strike_onepass_use(ra, op.peer_form(alt), link, ta), "(O)"))
    out2 = book.strike_onepass_use(ra, ask, link, ta)
    check("the approve place is struck in the same slot, for the same binding", out2.get("paid") == d0["binding"] and
          na in L.roster.tombstoned, out2.get("node"))
    rep_c, rep_a = book.replaced[nc], book.replaced[na]
    check("both replacements hold no consume or approve place of the credit's head",
          not {rep_c, rep_a} & (set(cp) | set(ap)) and rep_c != rep_a, (rep_c, rep_a))
    uk = op.use_key(d0)
    check("readers find the stand-ins only with the use slot, for this statement only",
          set(op.stand_ins(V, cref, "consume", st, uk)) == {nc} and set(op.stand_ins(V, cref, "approve", st, uk)) == {na} and
          op.stand_ins(V, cref, "consume", st) == {} and op.stand_ins(V, cref, "consume", H("x"), uk) == {} and
          op.stand_ins(V, cref, "sign", st, uk) == {})
    check("the burns' epochs do not count against this payment's new head (own_hard with the use slot)",
          set(book.hard.get(slot, ())) <= op.own_hard(V, op.ref_of(h), d0["bd"], d0) and
          not set(book.hard.get(slot, ())) & op.own_hard(V, op.ref_of(h), d0["bd"]), sorted(book.hard.get(slot, ())))

    unhush([qc[1]])
    calls0 = net.calls.get("fill_use", 0)
    got4 = {}
    w4 = why(lambda: got4.update(r=op.carry_on(net, ps[0], then=[runner], again=True)))
    check("asked again, the runner gets the replacements' answers and the payment finishes", w4 is None, w4)
    paid4 = op.Credit(V, got4["r"][0]).check(V, ws[1]) if w4 is None else None
    check("the payee's check passes: the payment is made and accepted", paid4 is not None and paid4[0] == U, paid4 and paid4[0])
    check("two answers came through the replacements' door", net.calls.get("fill_use", 0) - calls0 == 2,
          net.calls.get("fill_use", 0) - calls0)
    pl = op.places(V, h, "sign")
    kept = next((net.seat(s)._kept("request", d0["bd"]) for s in pl if net.seat(s)._kept("request", d0["bd"]) is not None), None)
    check("a signer of the paying head kept the request with round 1's answers", kept is not None and len(kept) > V.rec)
    r1 = kept[-V.rec:]
    cons = op.named(V, cref, "consume", st, r1[:96 + V.nb], uk)
    appr = op.named(V, cref, "approve", st, r1[96 + V.nb:], uk)
    check("round 1's answers name the struck consume and approve places, each once",
          nc in cons and na in appr and len(set(cons)) == len(cons) >= P.n and len(set(appr)) == len(appr) >= P.u, (cons, appr))
    check("they hold with the use slot", op.both(V, cref, ("consume", "approve"), st, r1, uk))
    check("without the use slot the stand-ins are not counted: they fail", not op.both(V, cref, ("consume", "approve"), st, r1))
    P.strike_verifier = False
    off = op.both(V, cref, ("consume", "approve"), st, r1, uk)
    P.strike_verifier = True
    check("with Params.strike_verifier off the approve stand-in is not counted: they fail", off is False)
    check("read as another statement they fail", not op.both(V, cref, ("consume", "approve"), H("other"), r1, uk))

    usep = op.use_packet(d0)
    da = op.read_request(V, op.peer_form(alt), link, "sign")
    alt_use = op.use_packet(da)
    check("R: the replacement refuses another payment with the same credit",
          *refuses(lambda: net.seat(rep_c).fill_use(alt_use, link, nc), "(R)"))
    w5 = why(lambda: op.Seat.use(net.seat(qc[2]), alt_use, link))
    check("O: a consume place that never answered refuses the other payment once the slot is recorded", w5 is not None and "(O)" in w5, w5)
    stranger = next(s for s in sorted(L.net.checkers) if s not in cp and s not in ap and s not in {rep_c, rep_a}
                    and s not in L.roster.tombstoned)
    check("R: a seat that is not the replacement can't fill the place",
          *refuses(lambda: net.seat(stranger).fill_use(usep, link, nc), "replacement"))
    check("R: the replacement can't fill a place not struck",
          *refuses(lambda: net.seat(rep_c).fill_use(usep, link, qc[1]), "replacement"))
    check("a seat of the credit's head can't fill a place",
          *refuses(lambda: net.seat(cp[-1] if cp[-1] not in qc else cp[0]).fill_use(usep, link, nc), "not a replacement"))
    check("the consume replacement can't fill the approve place",
          *refuses(lambda: net.seat(rep_c).fill_use(usep, link, na), "replacement"))
    check("the replacement can't answer through the head's signer door for its place",
          *refuses(lambda: net.seat(rep_c).fill(ask, link, nc)))
    again = net.seat(rep_c).fill_use(usep, link, nc)
    check("D: asked again, the replacement gives its answer again from its one durable row", len(again) == 96)
    P.strike = False
    w = why(lambda: net.seat(rep_c).fill_use(usep, link, nc))
    P.strike = True
    check("with Params.strike off the replacement answers nothing", w is not None, w)
    rc2 = book.open_onepass_use(ask, link, qc[2], cp.index(qc[2]), toll(3))
    book.publish_randomness(rc2)
    out3 = book.strike_onepass_use(rc2, ask, link, testify(rc2))
    check("a second consume strike in the slot is taken (cap 2)", out3.get("paid") == d0["binding"], out3.get("node"))
    third = next(s for s in cp if s not in L.roster.tombstoned)
    rc3 = book.open_onepass_use(ask, link, third, cp.index(third), toll(4))
    check("C per tier: a third consume case in the slot is refused at the draw", *refuses(lambda: book.publish_randomness(rc3), "cap"))
    check("round 1's answers still hold with three stand-ins on record", op.both(V, cref, ("consume", "approve"), st, r1, uk))

    for tries in range(1, 9):
        paid_by6, got6 = dict(ws[1].head), {}
        w6 = why(lambda: got6.update(r=op.pay(net, ps[1], ws[0].account, U // 2, runner=outsider(ws[1].head))))
        if w6 is not None:
            break
        ref6 = op.ref_of(paid_by6)
        mute = lambda s: s in L.roster.tombstoned or "use" in net.seat(s).__dict__
        b_c = sum(mute(s) for s in op.places(V, ref6, "consume"))
        b_a = sum(mute(s) for s in op.places(V, ref6, "approve"))
        if b_c <= P.m - P.n - 1 and b_a <= P.v - P.u:
            break
    check("both accounts pay on afterwards", w6 is None, (w6, tries))

    c6 = op.Credit(V, got6["r"][0])
    c6.check(V, ws[0])
    h7, cref6 = ws[0].head, op.ref_of(paid_by6)
    cp6 = op.places(V, cref6, "consume")
    own7 = set(op.places(V, h7, "sign")) | set(op.places(V, h7, "accept"))
    q7 = sorted((s for s in cp6 if s not in L.roster.tombstoned), key=lambda s: s in own7)[:3]
    r7 = outsider(h7, cref6)
    link7 = net.seat(r7).key()
    hush(q7)
    w7 = why(lambda: op.pay(net, ps[0], ws[1].account, U // 4, credit=c6, runner=r7))
    ask7 = op.peer_form(bytes.fromhex(ps[0].pending()["request"]))
    d7 = op.read_request(V, ask7, link7, "sign")
    slot7 = core.strike_use_slot(d7["credit"]["nul"], h7["account"])
    rq = book.open_onepass_use(ask7, link7, q7[0], cp6.index(q7[0]), toll(5))
    book.publish_randomness(rq)
    book.strike_onepass_use(rq, ask7, link7, testify(rq))
    check("§5: a second credit stalls in round 1 and one of its seats is struck; its use slot is recorded",
          "round 1" in (w7 or "") and book.paid.get(slot7) == d7["binding"], w7)
    back = op.give_up(net, ps[0], r7, now=True)[0]
    c7 = op.Credit(V, back)
    c7.check(V, ws[0])
    check("§5: that payment is given up (round 2 never began) and the credit comes back", c7.digest() == c6.digest())
    unhush(q7[1:2])
    calls7, got8 = net.calls.get("fill_use", 0), {}
    w8 = why(lambda: got8.update(r=op.pay(net, ps[0], ws[1].account, U // 4, credit=c7, runner=r7)))
    p8 = op.Credit(V, got8["r"][0]).check(V, ws[1]) if w8 is None else None
    check("§5: the next payment, freed from it, moves the record to itself (shown to the book by the runner) and finishes "
          "with the replacement's answer", w8 is None and p8 is not None and book.paid.get(slot7) not in (None, d7["binding"])
          and net.calls.get("fill_use", 0) > calls7, (w8, net.calls.get("fill_use", 0) - calls7))
    check("§5: the book refuses to move a record for a request whose path does not hold the recorded payment",
          *refuses(lambda: book.follow_onepass_use(ask7, link7), "(O)"))
    book.close()
    b2 = strike.StrikeBook(P, L.roster, clock=clk, sleep=clk.sleep, path=path)
    check("step 1': a book reopened from its log keeps the use slot's paid record, statement and strikes",
          b2.paid.get(slot) == book.paid.get(slot) and b2.st == book.st and b2.struck == book.struck and
          op.both(V, cref, ("consume", "approve"), st, r1, uk))

    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    ok = sum(o["pass"] for o in OUT)
    json.dump({"test": "onepass_strike_use_test", "passed": ok, "total": len(OUT), "seconds": round(time.time() - T0, 1),
               "checks": OUT}, open(os.path.join(R0, "results", "onepass_strike_use_test.json"), "w"), indent=1)
    print(f"{ok} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    return ok == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
