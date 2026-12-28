import json, os, sys, tempfile, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2.core import Params, Refused, Roster
from ecash2.strike import Holder, StrikeBook, alive_msg, no_answer_msg

OUT, T0 = [], time.time()
TMP = tempfile.mkdtemp(prefix="strike_")

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refuses(f, tag):
    try:
        f()
    except Refused as e:
        return tag in str(e), str(e)
    return False, "no refusal"

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

def world(seats=1000, **kw):
    kw.setdefault("strike_window", 0.0)
    P = Params(n=50, m=54, v=17, u=15, strike=True, **kw)
    sks = {f"s{i:04d}": SigningKey.generate() for i in range(seats)}
    R = Roster()
    R.new_epoch({s: k.verify_key.encode().hex() for s, k in sks.items()}, require_pop=False)
    clk = Clock()
    return P, R, sks, StrikeBook(P, R, clock=clk), clk

def testify(book, sks, req, k):
    r = book.requests[req]
    msg = no_answer_msg(req, r["node"], r["slot"])
    return {w: sks[w].sign(msg).signature for w in book.draw(req)[:k]}

def part1():

    P = Params(n=50, m=54, v=17, u=15)
    ok, d = refuses(lambda: StrikeBook(P, Roster()), "Params.strike is off")
    check("switch off: no strike book", ok, d)

    P, R, sks, book, clk = world()
    slot, A, B = b"slot-1" * 4, b"A" * 32, b"B" * 32
    node = "s0007"

    slot0 = b"slot-0" * 4

    req = book.open_request(node, slot0, 3)
    ok, d = refuses(lambda: book.draw(req), "randomness")
    check("W: no draw before the roster's randomness", ok, d)
    book.publish_randomness(req)
    d1, d2 = book.draw(req), book.draw(req)
    check("W: the draw is fixed and recomputable", d1 == d2 and len(d1) == 500 and node not in d1, len(d1))
    ok, d = refuses(lambda: book.open_request(node, slot0, 3), "per window")
    check("W: a second request inside 60 s refused", ok, d)
    ok, d = refuses(lambda: book.publish_randomness(req), "already published")
    check("W: the randomness cannot be re-rolled", ok, d)
    outsider = next(s for s in sks if s not in d1 and s != node)
    t = testify(book, sks, req, 250)
    t[outsider] = sks[outsider].sign(no_answer_msg(req, node, slot0)).signature
    ok, d = refuses(lambda: book.strike(req, A, t, ), "outside the draw")
    check("W: a witness outside the draw refused", ok, d)

    ok, d = refuses(lambda: book.strike(req, A, testify(book, sks, req, 250), ), "251 needed")
    check("250 of 500 'no answer': no strike", ok, d)
    bad = testify(book, sks, req, 251)
    w0 = next(iter(bad))
    bad[w0] = sks[w0].sign(b"something else").signature
    ok, d = refuses(lambda: book.strike(req, A, bad, ), "bad witness")
    check("a forged witness signature refused", ok, d)

    ok, d = refuses(lambda: book.answer(req, None, sks["s0001"].sign(alive_msg(req, node, slot0, None)).signature),
                    "not signed by the node")
    check("A: an answer not signed by the node does not count", ok, d)
    book.answer(req, None, sks[node].sign(alive_msg(req, node, slot0, None)).signature)
    ok, d = refuses(lambda: book.strike(req, A, testify(book, sks, req, 500), ), "answered")
    check("A: a signed answer voids the strike even against 500 of 500 testimony", ok, d)
    check("A: the node keeps its stake and seat", node not in R.tombstoned)

    P1, R1, sks1, book1, clk1 = world(strike_window=60.0)
    req1 = book1.open_request("s0011", slot, 4)
    book1.publish_randomness(req1)
    t1 = testify(book1, sks1, req1, 500)
    ok, d = refuses(lambda: book1.strike(req1, A, t1), "ping window is still open")
    check("F1: 500 of 500 'no answer' at once: no strike inside the 60 s window", ok, d)
    clk1.t += 59.0
    ok, d = refuses(lambda: book1.strike(req1, A, t1), "ping window is still open")
    check("F1: still none at 59 s", ok, d)
    check("F1: the node keeps its seat meanwhile", "s0011" not in R1.tombstoned)
    clk1.t += 1.0
    try:
        book1.strike(req1, A, t1)
        ok, d = "s0011" in R1.tombstoned, "struck at 60 s"
    except Refused as x:
        ok, d = False, str(x)
    check("F1: at 60 s the strike goes through", ok, d)

    clk.t += 61
    req = book.open_request(node, slot, 3)
    book.publish_randomness(req)
    out = book.strike(req, A, testify(book, sks, req, 251))
    check("251 of 500: struck, burned, slot recorded paid", node in R.tombstoned and book.paid[slot] == A, out["place"])
    check("F7: the burn's own epoch is recorded, from burn itself", out["opened"] is not None and
          book.hard[slot] == {out["opened"]} and book.rep_epoch[node] == out["opened"], out["opened"])
    n2 = "s0011"
    req2 = book.open_request(n2, slot, 5)
    book.publish_randomness(req2)
    ok, d = refuses(lambda: book.strike(req2, B, testify(book, sks, req2, 251)), "(O)")
    check("O: a second paid record naming another body refused", ok, d)
    book.strike(req2, A, testify(book, sks, req2, 251))
    check("O: a second strike naming the same body goes through", n2 in R.tombstoned)
    n3 = "s0012"
    req3 = book.open_request(n3, slot, 8)
    ok, d = refuses(lambda: book.publish_randomness(req3), "(C, F2)")
    check("C: a third request in the slot gets no draw, so no third struck place", ok, d)
    other = b"slot-2" * 4
    clk.t += 61
    req4 = book.open_request(n3, other, 8)
    book.publish_randomness(req4)
    book.strike(req4, B, testify(book, sks, req4, 251))
    check("C: strikes in another slot do not count against it", n3 in R.tombstoned and book.paid[other] == B)
    ok, d = refuses(lambda: book.open_request(n3, slot, 8), "already burned")
    check("a burned node cannot be struck again", ok, d)

    y = book.replaced[node]
    rep = Holder(P, y, sks[y], os.path.join(TMP, "rep.db"), book)
    ok, d = refuses(lambda: rep.sign(slot, B, for_node=node), "only the recorded body")
    check("R: replacement refuses another body", ok, d)
    ok, d = refuses(lambda: rep.sign(b"slot-3" * 4, A, for_node=node), "not struck in this slot")
    check("R: replacement signs nothing in a slot not recorded", ok, d)

    other = b"slot-4" * 4
    book.paid[other] = A
    ok, d = refuses(lambda: book.may_replace_sign(node, y, other, A), "not struck in this slot")
    check("R: a slot recorded paid, but this node's place not struck there", ok, d)
    del book.paid[other]
    ok, d = refuses(lambda: rep.sign(slot, A, for_node="s0011"), "not this node's replacement")
    check("R: only the named replacement", ok, d)
    rep.sign(slot, A, for_node=node)
    check("R: replacement signs the recorded body", rep.record(slot) == A)

    path = os.path.join(TMP, "h.db")
    h = Holder(P, "s0100", sks["s0100"], path)
    h.sign(slot, A)
    ok, d = refuses(lambda: h.sign(slot, B), "(D)")
    check("D: a second body in the slot refused", ok, d)
    h.close()
    h = Holder(P, "s0100", sks["s0100"], path)
    ok, d = refuses(lambda: h.sign(slot, B), "(D)")
    check("D: still refused after a restart from the same file", ok, d)
    check("D: the same body may be signed again (an honest retry)", len(h.sign(slot, A)) == 64)
    h.close()

    P3, R3, sks3, book3, clk3 = world()
    import ecash2.strike as SM
    real = SM.burn

    def burn_then_another(roster, seats, **kw):
        out = real(roster, seats, **kw)
        roster.reepoch()
        return out
    SM.burn = burn_then_another
    try:
        s7 = b"slot-7" * 4
        rq = book3.open_request("s0040", s7, 1)
        book3.publish_randomness(rq)
        o7 = book3.strike(rq, A, testify(book3, sks3, rq, 251))
    finally:
        SM.burn = real
    check("F7: a burn running at the same time is not counted as this strike's epoch",
          book3.hard[s7] == {o7["opened"]} and R3.current() == o7["opened"] + 1 and book3.rep_epoch["s0040"] == o7["opened"],
          f"hard {sorted(book3.hard[s7])}, now {R3.current()}")

    P2, R2, sks2, book2, clk2 = world()
    s5 = b"slot-5" * 4
    rq = book2.open_request("s0020", s5, 2)
    ok, d = refuses(lambda: book2.rep_seed(rq), "before the roster's randomness")
    check("F2: no one knows the replacement before the randomness is published", ok, d)
    book2.publish_randomness(rq)
    want = __import__("ecash2.strike", fromlist=["pick_plain"]).pick_plain(R2, book2.rep_seed(rq), {"s0020"})
    book2.strike(rq, A, testify(book2, sks2, rq, 251))
    check("F2: the replacement is the one anyone recomputes from the published seed", book2.replaced["s0020"] == want,
          want)
    import inspect
    check("F2: strike takes no replacement from its caller",
          "replacement" not in inspect.signature(StrikeBook.strike).parameters)
    reps = set()
    for i in range(12):
        Pq, Rq, sq, bq, cq = world(seats=600)
        rq = bq.open_request("s0020", s5, 2)
        bq.publish_randomness(rq)
        bq.strike(rq, A, testify(bq, sq, rq, 251))
        reps.add(bq.replaced["s0020"])
    check("F2: same roster, node, slot and place, new request: the replacement moves (12 tries)", len(reps) >= 6,
          f"{len(reps)} distinct of 12")
    s6 = b"slot-6" * 4
    ra = book2.open_request("s0030", s6, 1)
    book2.publish_randomness(ra)
    book2.answer(ra, None, sks2["s0030"].sign(alive_msg(ra, "s0030", s6, None)).signature)
    rb = book2.open_request("s0031", s6, 2)
    book2.publish_randomness(rb)
    rc = book2.open_request("s0032", s6, 3)
    ok, d = refuses(lambda: book2.publish_randomness(rc), "(C, F2)")
    check("F2: a voided or unstruck request spends a draw: no shopping among requests in a slot", ok, d)

def slot_run(n, m, c, cap, k, X, s, durable=True):

    P = Params(n=n, m=m, v=1, u=1, strike=True, strike_draw=21, strike_need=11, strike_cap=cap, strike_window=0.0)
    seats = [f"p{i}" for i in range(m)] + [f"r{i}" for i in range(m)] + [f"w{i}" for i in range(30)]
    sks = {x: SigningKey.generate() for x in seats}
    R = Roster()
    R.new_epoch({x: sks[x].verify_key.encode().hex() for x in seats}, require_pop=False)
    clk = Clock()
    book = StrikeBook(P, R, clock=clk)
    slot, A, B = os.urandom(32), b"A" * 32, b"B" * 32
    places = seats[:m]
    corrupt, honest = places[:c], places[c:]
    signed = {A: set(corrupt), B: set(corrupt)}
    holders = {}
    for i, p in enumerate(honest):
        holders[p] = Holder(P, p, sks[p], os.path.join(TMP, f"{os.urandom(6).hex()}.db"))
        b = A if i < k else B
        holders[p].sign(slot, b)
        signed[b].add(p)
        if not durable:
            holders[p].close()
            holders[p] = Holder(P, p, sks[p], os.path.join(TMP, f"{os.urandom(6).hex()}.db"))
            try:
                holders[p].sign(slot, B if b == A else A)
                signed[B if b == A else A].add(p)
            except Refused:
                pass
    other = [p for p in honest if p not in signed[X]]
    struck = 0
    for j, p in enumerate(other[:s]):
        clk.t += 100
        req = book.open_request(p, slot, places.index(p))
        book.publish_randomness(req)
        try:
            book._strike(req, X, testify(book, sks, req, P.strike_draw), f"r{j}")

        except Refused:
            continue
        struck += 1
        rep = Holder(P, f"r{j}", sks[f"r{j}"], os.path.join(TMP, f"{os.urandom(6).hex()}.db"), book)
        for b in (A, B):
            try:
                rep.sign(slot, b, for_node=p)
                signed[b].add(p)
            except Refused:
                pass
        rep.close()
    for h in holders.values():
        h.close()
    return [b for b in (A, B) if len(signed[b]) >= n], struck

def part2():
    n, m, cap = 7, 9, 2
    gap = 2 * n - m
    worst = {}
    for c in range(0, gap - cap):
        twice = 0
        for k in range(0, m - c + 1):
            for X in (b"A" * 32, b"B" * 32):
                for s in range(0, cap + 1):
                    done, _ = slot_run(n, m, c, cap, k, X, s)
                    twice += len(done) == 2
        worst[c] = twice
        check(f"Claim 1 in code: n={n}, m={m}, cap {cap}, c={c}: no slot completes twice", twice == 0,
              f"{(m - c + 1) * 2 * (cap + 1)} schedules")

    c = gap - cap
    hit = any(len(slot_run(n, m, c, cap, k, X, cap)[0]) == 2 for k in range(m - c + 1) for X in (b"A" * 32, b"B" * 32))
    check(f"control: c + cap = 2n - m (c={c}) can complete twice", hit)
    hit = any(len(slot_run(n, m, 0, gap, k, X, gap)[0]) == 2 for k in range(m + 1) for X in (b"A" * 32, b"B" * 32))
    check(f"control: cap raised to 2n - m = {gap} can complete twice (C is what holds)", hit)
    hit = any(len(slot_run(n, m, 0, cap, k, b"A" * 32, 0, durable=False)[0]) == 2 for k in range(m + 1))
    check("control: records lost (D off) can complete twice with no strike at all", hit)

if __name__ == "__main__":
    part1()
    part2()
    took = round(time.time() - T0, 1)
    npass = sum(o["pass"] for o in OUT)
    print(f"{npass} of {len(OUT)} pass, {took} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "strike_test.json"), "w") as f:
        json.dump({"pass": npass, "of": len(OUT), "seconds": took, "checks": OUT}, f, indent=1)
    sys.exit(0 if npass == len(OUT) else 1)
