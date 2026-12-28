import json, os, sys, tempfile, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2.core import Params, Refused, Roster
from ecash2.strike import StrikeBook, alive_msg, no_answer_msg

OUT, T0 = [], time.time()
TMP = tempfile.mkdtemp(prefix="strike_restart_")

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

def world(seats=1000, cap=3):
    P = Params(n=50, m=54, v=17, u=15, strike=True, strike_window=0.0, strike_cap=cap)
    sks = {f"s{i:04d}": SigningKey.generate() for i in range(seats)}
    R = Roster()
    R.new_epoch({s: k.verify_key.encode().hex() for s, k in sks.items()}, require_pop=False)
    return P, R, sks, Clock()

def testify(book, sks, req):
    r = book.requests[req]
    msg = no_answer_msg(req, r["node"], r["slot"])
    return {w: sks[w].sign(msg).signature for w in book.draw(req)[:book.P.strike_need]}

def state(b):
    return (sorted((k.hex(), tuple(sorted((kk, str(vv)) for kk, vv in v.items()))) for k, v in b.requests.items()),
            sorted((k.hex(), v.hex()) for k, v in b.paid.items()), sorted((k.hex(), sorted(v)) for k, v in b.struck.items()),
            sorted(b.replaced.items()), sorted(b.rep_epoch.items()), sorted((k.hex(), sorted(v)) for k, v in b.hard.items()),
            sorted((k.hex(), v) for k, v in b.drawn.items()), sorted(b.last_req.items()),
            sorted((k.hex(), sorted(v)) for k, v in b.struck_nodes.items()))

def main():
    P, R, sks, clk = world()
    path = os.path.join(TMP, "book.db")
    book = StrikeBook(P, R, clock=clk, path=path)
    slot, A, B = b"slot-1" * 4, b"A" * 32, b"B" * 32

    req = book.open_request("s0007", slot, 3)
    book.close(); book = StrikeBook(P, R, clock=clk, path=path)
    check("restart after a request: the request is there", req in book.requests)
    ok, d = refuses(lambda: book.open_request("s0007", slot, 3), "per window")
    check("restart after a request: W's one request per window still holds", ok, d)

    rnd = book.publish_randomness(req)
    d1 = book.draw(req)
    book.close(); book = StrikeBook(P, R, clock=clk, path=path)
    ok, d = refuses(lambda: book.publish_randomness(req), "already published")
    check("restart after the randomness: it cannot be re-rolled", ok, d)
    check("restart after the randomness: the same draw", book.draw(req) == d1 and book.requests[req]["rand"] == rnd)
    check("restart after the randomness: the slot's draw count kept (F2)", book.draws_left(slot) == P.strike_cap - 1,
          book.draws_left(slot))

    r = book.requests[req]
    sig = sks["s0007"].sign(alive_msg(req, "s0007", slot, b"rec")).signature
    book.answer(req, b"rec", sig)
    tst = testify(book, sks, req)
    book.close(); book = StrikeBook(P, R, clock=clk, path=path)
    ok, d = refuses(lambda: book.strike(req, A, tst), "answered")
    check("restart after an answer: the request stays void (A)", ok, d)

    clk.t += P.strike_gap + 1
    req2 = book.open_request("s0011", slot, 5)
    book.publish_randomness(req2)
    out = book.strike(req2, A, testify(book, sks, req2))
    before = state(book)
    rep = book.replaced["s0011"]
    book.close(); book = StrikeBook(P, R, clock=clk, path=path)
    check("restart after a strike: the whole book is as before", state(book) == before)
    ok, d = refuses(lambda: book.strike(req2, A, testify(book, sks, req2)), "already struck")
    check("restart after a strike: the same request cannot strike again", ok, d)
    ok, d = refuses(lambda: book.may_replace_sign("s0011", rep, slot, B), "only the recorded body")
    check("restart after a strike: R still holds the replacement to the body recorded", ok, d)
    try:
        book.may_replace_sign("s0011", rep, slot, A)
        check("restart after a strike: the replacement may still sign the body recorded", True)
    except Refused as e:
        check("restart after a strike: the replacement may still sign the body recorded", False, e)
    check("restart after a strike: no second burn (the roster's epochs unchanged)", len(R.epochs) == 2, len(R.epochs))

    req3 = book.open_request("s0013", slot, 6)
    book.publish_randomness(req3)
    ok, d = refuses(lambda: book.strike(req3, B, testify(book, sks, req3)), "names another body")
    check("restart after a strike: O refuses a second paid record naming another body", ok, d)
    clk.t += P.strike_gap + 1
    req4 = book.open_request("s0017", slot, 7)
    ok, d = refuses(lambda: book.publish_randomness(req4), "cap is spent")
    check("restart after a strike: C, the slot's cap, counts draws from before the restart", ok, d)

    slot2 = b"slot-2" * 4
    req5 = book.open_request("s0019", slot2, 1)
    book.publish_randomness(req5)
    book._crash_before_burn = True
    try:
        book.strike(req5, A, testify(book, sks, req5))
        crashed = False
    except RuntimeError:
        crashed = True
    check("crash between the strike's entry and its burn (test switch)", crashed and "s0019" not in R.tombstoned)
    book.db.close(); book.db = None
    n_ep = len(R.epochs)
    book = StrikeBook(P, R, clock=clk, path=path)
    check("after that crash: the open burns the node once", "s0019" in R.tombstoned and len(R.epochs) == n_ep + 1,
          len(R.epochs) - n_ep)
    check("after that crash: replacement epoch is the epoch the burn opened", book.rep_epoch.get("s0019") == n_ep,
          book.rep_epoch.get("s0019"))
    book.close(); book = StrikeBook(P, R, clock=clk, path=path)
    check("a second restart burns nothing more", len(R.epochs) == n_ep + 1, len(R.epochs) - n_ep)

    slot3 = b"slot-3" * 4
    req6 = book.open_request("s0023", slot3, 2)
    book.publish_randomness(req6)
    import ecash2.strike as S
    real = S.StrikeBook._do

    def drop_burned(self, kind, d):
        if kind == "burned":
            raise RuntimeError("test: crash after the burn, before its log entry")
        return real(self, kind, d)
    S.StrikeBook._do = drop_burned
    try:
        book.strike(req6, A, testify(book, sks, req6))
    except RuntimeError:
        pass
    finally:
        S.StrikeBook._do = real
    burned_at = len(R.epochs) - 1
    book.db.close(); book.db = None
    book = StrikeBook(P, R, clock=clk, path=path)
    check("crash after the burn: the open does not burn again", len(R.epochs) == burned_at + 1, len(R.epochs))
    check("crash after the burn: the replacement's epoch is read back from the roster",
          book.rep_epoch.get("s0023") == burned_at and burned_at in book.hard.get(slot3, ()), book.rep_epoch.get("s0023"))
    book.close()

    P2, R2, sks2, clk2 = world()
    b1 = StrikeBook(P2, R2, clock=clk2)
    q = b1.open_request("s0007", slot, 3)
    b1.publish_randomness(q)
    b1.strike(q, A, testify(b1, sks2, q))
    b2 = StrikeBook(P2, R2, clock=clk2)
    q2 = b2.open_request("s0029", slot, 4)
    b2.publish_randomness(q2)
    try:
        b2.strike(q2, B, testify(b2, sks2, q2))
        lost = True
    except Refused:
        lost = False
    check("control: a book with no file forgets the slot's paid record (O lost)", lost)

if __name__ == "__main__":
    main()
    took = round(time.time() - T0, 1)
    npass = sum(o["pass"] for o in OUT)
    print(f"{npass} of {len(OUT)} pass, {took} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "strike_restart_test.json"), "w") as f:
        json.dump({"pass": npass, "of": len(OUT), "seconds": took, "checks": OUT}, f, indent=1)
    sys.exit(0 if npass == len(OUT) else 1)
