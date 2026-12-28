import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from dataclasses import replace
from nacl.signing import SigningKey
from ecash2.core import (Certificate, H, Lab, Params, Refused, Roster, Silent, Stall, accept_msg, acceptance_ok, canon,
                         head_digest, sig_msg, sigs_ok, signer_places, verifier_places)
from ecash2 import strike
from ecash2.strike import StrikeBook, no_answer_msg, pick_replacement, replaced_acceptors

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refuses(f, tag):
    try:
        f()
    except (Refused, Silent, Stall) as e:
        return tag in str(e), str(e)
    return False, "no refusal"

class Clock:
    def __init__(self):
        self.t, self.slept = 1000.0, 0.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d
        self.slept += d

def world(seats=1000, **kw):
    kw.setdefault("strike_window", 0.0)
    P = Params(n=50, m=54, v=17, u=15, strike=True, strike_verifier=True, **kw)
    sks = {f"s{i:04d}": SigningKey.generate() for i in range(seats)}
    R = Roster()
    R.new_epoch({s: k.verify_key.encode().hex() for s, k in sks.items()}, require_pop=False)
    clk = Clock()
    return P, R, sks, clk

def head(i=0):
    return {"account": "acct1", "index": i, "balance": 0, "fee_credit": 0, "epoch": 0, "beacon": "b1"}

def cert_for(P, R, h, tag):
    places = signer_places(P, R, h)
    body = {"old_head": h, "new_head": dict(h, index=h["index"] + 1), "outputs": [{"to": tag}], "folds": [], "fee": 0,
            "epoch": 0, "roster": R.digest(0), "places": H("places", canon(places)).hex()}
    return Certificate(body, {}, [], accept={})

def sign(c, sks, seat, serial=0):
    c.sigs[seat] = {"serial": serial, "sig": sks[seat].sign(sig_msg(c.digest(), seat, serial)).signature.hex()}

def acc(c, sks, seat, key=None):
    c.accept[seat] = (key or sks[seat]).sign(accept_msg(c.digest())).signature.hex()

def testify(book, sks, req, k):
    r = book.requests[req]
    msg = no_answer_msg(req, r["node"], r["slot"])
    return {w: sks[w].sign(msg).signature for w in book.draw(req)[:k]}

def certified(P, R, sks, h, tag, k=50):
    c = cert_for(P, R, h, tag)
    for s in signer_places(P, R, h)[:k]:
        sign(c, sks, s)
    return c

def strike_cert_unchecked(book, req, cert, testimony):

    import ecash2.strike as S
    keep = S.owner_auth_ok
    S.owner_auth_ok = lambda P, c: None
    try:
        return book.strike_accept(req, cert, testimony)
    finally:
        S.owner_auth_ok = keep

def part1():
    P, R, sks, clk = world()
    book = StrikeBook(P, R, clock=clk)
    h = head()
    vps, sps = verifier_places(P, R, h), signer_places(P, R, h)
    slot = head_digest(h)
    A = certified(P, R, sks, h, "payee-A")
    check("A is certified (50 of 50)", sigs_ok(P, R, A) is None, sigs_ok(P, R, A))
    silent = vps[-4:]
    for s in vps[:13]:
        acc(A, sks, s)
    check("13 of the 15 acceptances needed: acceptance fails before any strike", acceptance_ok(P, R, A, check_wires=False)
          is not None, acceptance_ok(P, R, A, check_wires=False))

    Poff = replace(P, strike_verifier=False)
    bk_off = StrikeBook(Poff, R, clock=clk)
    rq = bk_off.open_request(silent[0], slot, P.m + vps.index(silent[0]))
    bk_off.publish_randomness(rq)
    ok, d = refuses(lambda: strike_cert_unchecked(bk_off, rq, A, testify(bk_off, sks, rq, 251)), "strike_verifier is off")
    check("Params.strike_verifier off: a verifier place cannot be struck", ok, d)

    bk0 = StrikeBook(P, R, clock=clk)
    clk.t += 61
    rq = bk0.open_request(silent[0], slot, P.m + vps.index(silent[0]) - 1)
    bk0.publish_randomness(rq)
    ok, d = refuses(lambda: strike_cert_unchecked(bk0, rq, A, testify(bk0, sks, rq, 251)), "does not hold that verifier")
    check("a node named at a verifier place it does not hold is refused", ok, d)
    bk1 = StrikeBook(P, R, clock=clk)
    clk.t += 61
    rq = bk1.open_request(sps[-1], slot, len(sps) - 1)
    bk1.publish_randomness(rq)
    ok, d = refuses(lambda: strike_cert_unchecked(bk1, rq, A, testify(bk1, sks, rq, 251)), "signer place")
    check("strike_accept refuses a request that names a signer place", ok, d)
    clk.t += 61
    rq = bk1.open_request(silent[1], slot, P.m + vps.index(silent[1]))
    bk1.publish_randomness(rq)
    ok, d = refuses(lambda: bk1.strike_head(rq, h, A.digest(), testify(bk1, sks, rq, 251)), "only by strike_accept")
    check("strike_head refuses a request that names a verifier place", ok, d)

    U = certified(P, R, sks, head(7), "payee-U", k=49)
    bk2 = StrikeBook(P, R, clock=clk)
    v7 = verifier_places(P, R, head(7))
    rq = bk2.open_request(v7[0], head_digest(head(7)), P.m)
    bk2.publish_randomness(rq)
    ok, d = refuses(lambda: strike_cert_unchecked(bk2, rq, U, testify(bk2, sks, rq, 251)), "certified body")
    check("a verifier place is struck only for a certified body ([0101], the head's certified state)", ok, d)

    R.strike_book = book

    clk.t += 61
    n0 = silent[0]
    req = book.open_request(n0, slot, P.m + vps.index(n0))
    book.publish_randomness(req)
    ok, d = refuses(lambda: strike_cert_unchecked(book, req, A, testify(book, sks, req, 250)), "251 needed")
    check("250 'no answer' of 251: no strike", ok, d)

    want = pick_replacement(P, R, h, n0, book.taken(slot), book.rep_seed(req))
    out = strike_cert_unchecked(book, req, A, testify(book, sks, req, 251))
    y0 = book.replaced[n0]
    check("the replacement is the one anyone recomputes", y0 == want, y0)
    check("the replacement holds no signer or verifier place of the head and is live",
          y0 not in set(vps) | set(sps) and y0 not in R.tombstoned and y0 in R.epochs[R.current()])
    check("the struck verifier is burned and the slot recorded paid for A", n0 in R.tombstoned and book.paid[slot] == A.digest(),
          out.get("burned"))
    e1 = book.rep_epoch[n0]
    acc(A, sks, y0)
    check("the replacement accepts A: 14 counted (13 + the struck place)", replaced_acceptors(P, R, A) == [n0],
          replaced_acceptors(P, R, A))
    check("still short: 14 of 15", acceptance_ok(P, R, A, check_wires=False) is not None,
          acceptance_ok(P, R, A, check_wires=False))

    check("C per tier: the verifier strike spends none of the signer tier's draws",
          book.draws_left(slot) == P.strike_cap and book.draws_left(slot, verifier=True) == P.strike_cap - 1,
          (book.draws_left(slot), book.draws_left(slot, verifier=True)))

    clk.t += 61
    n1 = silent[1]
    req1 = book.open_request(n1, slot, P.m + vps.index(n1))
    book.publish_randomness(req1)
    strike_cert_unchecked(book, req1, A, testify(book, sks, req1, 251))
    y1 = book.replaced[n1]
    acc(A, sks, y1)
    check("two strikes, two replacements accept: 15 of 15, acceptance holds",
          acceptance_ok(P, R, A, check_wires=False) is None, sorted(replaced_acceptors(P, R, A)))
    check("the replacements count as the struck places, not as themselves",
          sorted(replaced_acceptors(P, R, A)) == sorted([n0, n1]) and y0 not in vps and y1 not in vps)

    acc(A, sks, n0)
    good = len(set(s for s in vps if s in A.accept) | set(replaced_acceptors(P, R, A)))
    check("node and its replacement both accept: the place counts once", good == 15, good)
    del A.accept[n0]

    clk.t += 61
    req2 = book.open_request(silent[2], slot, P.m + vps.index(silent[2]))
    ok, d = refuses(lambda: book.publish_randomness(req2), "(C, F2)")
    check("C: a third verifier request in the slot gets no draw", ok, d)

    B = certified(P, R, sks, h, "payee-B")
    for s in vps[:13]:
        acc(B, sks, s)
    acc(B, sks, y0)
    acc(B, sks, y1)
    check("R at the count: replacement acceptances of another body count for nothing",
          replaced_acceptors(P, R, B) == [] and acceptance_ok(P, R, B, check_wires=False) is not None)
    A2 = certified(P, R, sks, h, "payee-A")
    for s in vps[:13]:
        acc(A2, sks, s)
    acc(A2, sks, y0, key=SigningKey.generate())
    acc(A2, sks, y1)
    check("an acceptance under another key does not count", replaced_acceptors(P, R, A2) == [n1],
          replaced_acceptors(P, R, A2))
    check("switch off: the replacements' acceptances are not counted",
          acceptance_ok(replace(P, strike_verifier=False), R, A, check_wires=False) is not None)

    for i in range(20, 400):
        h3 = head(i)
        if not (set(signer_places(P, R, h3)) | set(verifier_places(P, R, h3))) & R.tombstoned:
            break
    s3, v3, slot3 = signer_places(P, R, h3), verifier_places(P, R, h3), head_digest(h3)
    C = certified(P, R, sks, h3, "payee-C", k=49)
    clk.t += 61
    rs = book.open_request(s3[-1], slot3, len(s3) - 1)
    book.publish_randomness(rs)
    book.strike_head(rs, h3, C.digest(), testify(book, sks, rs, 251))
    D = certified(P, R, sks, h3, "payee-D")
    clk.t += 61
    rv = book.open_request(v3[-1], slot3, P.m + len(v3) - 1)
    book.publish_randomness(rv)
    ok, d = refuses(lambda: strike_cert_unchecked(book, rv, D, testify(book, sks, rv, 251)), "(O)")
    check("O across tiers: a verifier strike cannot record another body in a slot a signer strike recorded", ok, d)

    for i in range(400, 1200):
        h4 = head(i)
        if n0 in verifier_places(P, R, h4):
            break
    E = certified(P, R, sks, h4, "payee-E")
    for s in verifier_places(P, R, h4):
        if s != n0:
            acc(E, sks, s)
    acc(E, sks, y0)
    check("another head of the burned verifier: its replacement is not counted there",
          replaced_acceptors(P, R, E) == [], replaced_acceptors(P, R, E))

    import tempfile
    path = os.path.join(tempfile.mkdtemp(), "book.sqlite")
    P2, R2, sks2, clk2 = world()
    bk = StrikeBook(P2, R2, clock=clk2, path=path)
    h5 = head(0)
    A5 = certified(P2, R2, sks2, h5, "payee-A")
    v5 = verifier_places(P2, R2, h5)
    rq = bk.open_request(v5[0], head_digest(h5), P2.m)
    bk.publish_randomness(rq)
    strike_cert_unchecked(bk, rq, A5, testify(bk, sks2, rq, 251))
    y5 = bk.replaced[v5[0]]
    bk.close()
    bk2 = StrikeBook(P2, R2, clock=clk2, path=path)
    check("restart: the verifier strike, its replacement and the tier's draw count survive",
          bk2.replaced.get(v5[0]) == y5 and bk2.paid.get(head_digest(h5)) == A5.digest()
          and bk2.draws_left(head_digest(h5), verifier=True) == P2.strike_cap - 1
          and bk2.draws_left(head_digest(h5)) == P2.strike_cap,
          (bk2.draws_left(head_digest(h5), verifier=True), bk2.draws_left(head_digest(h5))))
    bk2.close()

def part2():
    P = Params(n=50, m=54, v=17, u=15, strike=True, strike_verifier=True, strike_draw=120, strike_need=61,
               strike_gap=0.0, batch_signatures=os.environ.get("ECASH2_BATCH_SIGS") == "1")
    lab = Lab(P, seats=300, seed=11)
    clk = Clock()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep)
    shop = lab.open_account("shop", 0)
    w = lab.open_account("a1", 1_000_000)
    h = dict(w.head)
    vps, sps = verifier_places(P, lab.roster, h), signer_places(P, lab.roster, h)
    silent = vps[-4:]
    lab.set_behavior(silent, "silent")
    cert = w.pay([{"payee": shop.account, "amount": 10_000}])
    check("four silent verifiers (two spares): the payment is certified but not accepted",
          sigs_ok(P, lab.roster, cert) is None and getattr(w, "accept_error", None) is not None,
          getattr(w, "accept_error", None))
    e0 = lab.roster.current()
    got = strike.fill_accept(w, book, cert)
    check("fill_accept strikes two verifier places, in place order", list(got) == silent[:2], got)
    check("F1: the wallet waited out the ping window", clk.slept >= P.strike_window, clk.slept)
    check("both burned; epochs opened", all(n in lab.roster.tombstoned for n in got) and lab.roster.current() >= e0 + 1,
          f"epoch {e0} -> {lab.roster.current()}")
    check("acceptance holds with the two replacements counted", acceptance_ok(P, lab.roster, cert) is None,
          acceptance_ok(P, lab.roster, cert))
    check("the replacements hold no place of the head", not (set(got.values()) & (set(vps) | set(sps))))
    n0, y0 = silent[0], got.get(silent[0])
    check("the replacement's own record holds this body for the head (first copy wins)",
          lab.net.checkers[y0].mem.lookup(H("vhead", h["account"], h["index"]))[0] == cert.digest())
    w.accept_error = None
    try:
        c2 = w.pay([{"payee": shop.account, "amount": 5_000}])
        ok, d = sigs_ok(P, lab.roster, c2) is None, "certified"
    except Exception as x:
        ok, d = False, repr(x)
    check("the next payment from the new head goes through", ok, d)

    B = Certificate(dict(cert.body, fee=cert.body["fee"] + 1), dict(cert.sigs), list(cert.skips), cert.prev,
                    cert.folds, None, None, cert.releases)
    w.sign_owner(B)
    ok, d = refuses(lambda: lab.net.checkers[y0].accept(B, for_node=n0), "(R)")
    check("R: the replacement refuses another body of the same head", ok, d)
    other = next(s for s in lab.net.checkers if s not in set(vps) | set(sps) and s not in got.values()
                 and s not in lab.roster.tombstoned)
    ok, d = refuses(lambda: lab.net.checkers[other].accept(cert, for_node=n0), "(R)")
    check("a seat that is not the replacement cannot accept for the struck place", ok, d)
    ok, d = refuses(lambda: lab.net.checkers[y0].accept(cert, for_node=silent[3]), "not struck")
    check("a replacement cannot accept for a place not struck in this slot", ok, d)
    lab.set_behavior([silent[3]], "honest")
    ok, d = refuses(lambda: lab.net.checkers[silent[3]].accept(B), "(O)")
    check("O at a verifier place: another body of the recorded slot is refused", ok, d)
    P_off = replace(P, strike_verifier=False)
    keep = lab.net.checkers[y0].P
    lab.net.checkers[y0].P = P_off
    ok, d = refuses(lambda: lab.net.checkers[y0].accept(cert, for_node=n0), "strike_verifier is off")
    lab.net.checkers[y0].P = keep
    check("switch off at the Checker: no replacement acceptance", ok, d)

def main():
    part1()
    part2()
    npass = sum(o["pass"] for o in OUT)
    print(f"{npass} of {len(OUT)} pass, {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "strike_verifier_test.json"), "w") as f:
        json.dump({"pass": npass, "of": len(OUT), "seconds": round(time.time() - T0, 1), "checks": OUT}, f, indent=1)
    sys.exit(0 if npass == len(OUT) else 1)

if __name__ == "__main__":
    main()
