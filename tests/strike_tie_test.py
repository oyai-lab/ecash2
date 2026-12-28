import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from dataclasses import replace
from nacl.signing import SigningKey
from ecash2.core import (Certificate, H, Params, Refused, Roster, canon, head_digest, sig_msg, sigs_ok, signer_places,
                         valid_signers, verifier_places)
from ecash2.strike import StrikeBook, no_answer_msg, pick_replacement

OUT, T0 = [], time.time()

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

def head(i=0):
    return {"account": "acct1", "index": i, "balance": 0, "fee_credit": 0, "epoch": 0, "beacon": "b1"}

def cert_for(P, R, h, tag):
    places = signer_places(P, R, h)
    body = {"old_head": h, "new_head": dict(h, index=h["index"] + 1), "outputs": [{"to": tag}], "folds": [], "fee": 0,
            "epoch": 0, "roster": R.digest(0), "places": H("places", canon(places)).hex()}
    return Certificate(body, {}, [])

def sign(c, sks, seat, serial=0, key=None):
    c.sigs[seat] = {"serial": serial, "sig": (key or sks[seat]).sign(sig_msg(c.digest(), seat, serial)).signature.hex()}

def testify(book, sks, req, k):
    r = book.requests[req]
    msg = no_answer_msg(req, r["node"], r["slot"])
    return {w: sks[w].sign(msg).signature for w in book.draw(req)[:k]}

def main():
    P, R, sks, book, clk = world()
    h = head()
    places = signer_places(P, R, h)
    silent = places[-5:]
    A = cert_for(P, R, h, "payee-A")
    for s in places[:49]:
        sign(A, sks, s)
    check("49 of 50 before any strike: the certificate does not check", sigs_ok(P, R, A) is not None, sigs_ok(P, R, A))

    node, k = silent[0], places.index(silent[0])
    slot = head_digest(h)

    bk0 = StrikeBook(P, R, clock=clk)
    req_bad = bk0.open_request(node, slot, k + 1)
    bk0.publish_randomness(req_bad)
    ok, d = refuses(lambda: bk0.strike_head(req_bad, h, A.digest(), testify(bk0, sks, req_bad, 251)), "does not hold")
    check("a node named at a place it does not hold is refused", ok, d)
    book = StrikeBook(P, R, clock=clk)

    clk.t += 61
    req_o = book.open_request(node, head_digest(head(5)), k)
    book.publish_randomness(req_o)
    ok, d = refuses(lambda: book.strike_head(req_o, h, A.digest(), testify(book, sks, req_o, 251)), "another slot")
    check("a request for another slot cannot strike in this one", ok, d)

    clk.t += 61
    req = book.open_request(node, slot, k)
    book.publish_randomness(req)
    want = pick_replacement(P, R, h, node, book.taken(slot), book.rep_seed(req))
    out = book.strike_head(req, h, A.digest(), testify(book, sks, req, 251))
    y = book.replaced[node]
    held = set(signer_places(P, R, h)) | set(verifier_places(P, R, h))
    check("the replacement is the one anyone recomputes", y == want, y)
    check("the replacement holds no signer or verifier place of the head and is live",
          y not in held and y not in R.tombstoned and y in R.epochs[R.current()], f"epoch now {R.current()}")
    check("the struck node is burned and the slot recorded paid for A", node in R.tombstoned and book.paid[slot] == A.digest(),
          out["burned"])

    check("struck but the replacement has not signed: still 49", sigs_ok(P, R, A) is not None, sigs_ok(P, R, A))
    sign(A, sks, y)
    check("the replacement signs A: 50 of 50, the certificate checks", sigs_ok(P, R, A) is None,
          len(valid_signers(P, R, A)))
    check("the replacement counts as the struck place, not as itself",
          node in valid_signers(P, R, A) and y not in valid_signers(P, R, A))

    sign(A, sks, node)
    check("node and its replacement both sign: the place counts once", len(valid_signers(P, R, A)) == 50,
          len(valid_signers(P, R, A)))
    del A.sigs[node]

    B = cert_for(P, R, h, "payee-B")
    for s in places[:49]:
        sign(B, sks, s)
    sign(B, sks, y)
    check("R at the checker: the replacement's signature on another body does not count", sigs_ok(P, R, B) is not None,
          sigs_ok(P, R, B))

    A2 = cert_for(P, R, h, "payee-A")
    for s in places[:49]:
        sign(A2, sks, s)
    sign(A2, sks, y, key=SigningKey.generate())
    check("a replacement signature under another key does not count", sigs_ok(P, R, A2) is not None, sigs_ok(P, R, A2))

    Poff = replace(P, strike=False)
    check("switch off: the replacement's signature is not counted", sigs_ok(Poff, R, A) is not None, sigs_ok(Poff, R, A))

    clk.t += 61
    node2, k2 = silent[1], places.index(silent[1])
    req2 = book.open_request(node2, slot, k2)
    book.publish_randomness(req2)
    out2 = book._strike(req2, A.digest(), testify(book, sks, req2, 251), places[0])
    check("guard: a replacement that holds a place of the head is never counted for the struck place",
          len(valid_signers(P, R, A)) == 50, len(valid_signers(P, R, A)))

    clk.t += 61
    node3, k3 = silent[2], places.index(silent[2])
    req3 = book.open_request(node3, slot, k3)
    ok, d = refuses(lambda: book.publish_randomness(req3), "(C, F2)")
    check("C holds: a third request in the slot gets no draw, so strike_head cannot strike a third place", ok, d)

    for i in range(1, 400):
        h2 = head(i)
        if node in signer_places(P, R, h2):
            break
    C = cert_for(P, R, h2, "payee-C")
    p2 = signer_places(P, R, h2)
    for s in p2:
        if s != node:
            sign(C, sks, s)
    sign(C, sks, y)
    check("another head of the burned node: its replacement is not counted there (R: only the slot recorded)",
          node not in valid_signers(P, R, C) and len(valid_signers(P, R, C)) == P.m - 1, len(valid_signers(P, R, C)))

    npass = sum(o["pass"] for o in OUT)
    print(f"{npass} of {len(OUT)} pass, {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "strike_tie_test.json"), "w") as f:
        json.dump({"pass": npass, "of": len(OUT), "seconds": round(time.time() - T0, 1), "checks": OUT}, f, indent=1)
    sys.exit(0 if npass == len(OUT) else 1)

if __name__ == "__main__":
    main()
