import json, os, sys, tempfile, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Certificate, Lab, Params, Refused, Silent, Stall, head_digest, sigs_ok, signer_places, burn
from ecash2 import strike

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

class FakeClock:
    def __init__(self):
        self.t, self.slept = 1000.0, 0.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d
        self.slept += d

def lab_with(admit=True, gap=0.0, path=None, seed=7):
    P = Params(n=50, m=54, v=17, u=15, strike=True, strike_admit=admit, strike_draw=120, strike_need=61, strike_gap=gap)
    lab = Lab(P, seats=300, seed=seed)
    clk = FakeClock()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep, path=path)
    book.waited = clk
    shop = lab.open_account("shop", 0)
    return P, lab, book, shop, clk

def quiet(lab, w, k):
    from ecash2.core import verifier_places
    places = signer_places(lab.P, lab.roster, w.head)
    vps = set(verifier_places(lab.P, lab.roster, w.head))
    pick = [s for s in places if s not in vps][-k:]
    lab.set_behavior(pick, "silent")
    return pick

def unsigned(w, shop, amt=10_000):
    return w.build([{"payee": shop.account, "amount": amt}], [], epoch=w.roster.current())

def toll(amount=1, tid=None):
    return {"id": tid or os.urandom(16).hex(), "amount": amount}

def main():

    P0, lab0, book0, shop0, _ = lab_with(admit=False)
    w0 = lab0.open_account("a0", 1_000_000)
    c0 = w0.sign_owner(unsigned(w0, shop0))
    pl0 = signer_places(P0, lab0.roster, w0.head)
    ok, d = refuses(lambda: book0.open_cert_request(c0, pl0[0], 0, toll()), "strike_admit is off")
    check("switch off: open_cert_request refused", ok, d)
    P, lab, book, shop, clk = lab_with(admit=True)
    ok, d = refuses(lambda: book.open_request("s0001", b"\0" * 32, 0), "only from a certificate")
    check("switch on: the bare-slot API is shut (N3)", ok, d)

    w = lab.open_account("a1", 1_000_000)
    h = dict(w.head)
    silent = quiet(lab, w, 5)
    try:
        cert, got = strike.pay(w, book, [{"payee": shop.account, "amount": 10_000}])
        ok, d = sigs_ok(P, lab.roster, cert) is None and list(got) == [silent[0]], got
    except Exception as x:
        ok, d = False, repr(x)
    check("admission on: five silent places of 54, one struck, the payment completes", ok, d)
    acct = h["account"] if isinstance(h["account"], str) else bytes(h["account"]).hex()
    check("the case's toll is spent and the account's case is counted", len(book.tolls) == 1 and len(book.acct_reqs.get(acct, ())) == 1,
          f"{len(book.tolls)} tolls, {book.acct_reqs.get(acct)}")

    w2 = lab.open_account("a2", 1_000_000)
    pl = signer_places(P, lab.roster, w2.head)
    n0 = len(book.requests)
    c_no = unsigned(w2, shop)
    ok, d = refuses(lambda: book.open_cert_request(c_no, pl[1], 1, toll()), "owner")
    check("F8: a certificate without the owner's authorization opens no case", ok, d)
    c_bad = w2.sign_owner(unsigned(w2, shop))
    c_bad.owner = w.sign_owner(unsigned(w, shop)).owner
    ok, d = refuses(lambda: book.open_cert_request(c_bad, pl[1], 1, toll()), "owner")
    check("F8: authorization by another account's owner opens no case", ok, d)
    c2 = w2.sign_owner(unsigned(w2, shop))
    ok, d = refuses(lambda: book.open_cert_request(c2, pl[1], 2, toll()), "does not hold that place")
    check("checks before work: a node named at a place it does not hold", ok, d)
    outsider = next(s for s in lab.roster.epochs[lab.roster.current()] if s not in pl)
    ok, d = refuses(lambda: book.open_cert_request(c2, outsider, 1, toll()), "does not hold that place")
    check("checks before work: a seat that holds no place of the head", ok, d)
    ok, d = refuses(lambda: book.open_cert_request(c2, pl[1], 1, None), "no toll")
    check("toll: none given", ok, d)
    ok, d = refuses(lambda: book.open_cert_request(c2, pl[1], 1, toll(0)), "too small")
    check("toll: below P.strike_toll", ok, d)
    spent = next(iter(book.tolls))
    ok, d = refuses(lambda: book.open_cert_request(c2, pl[1], 1, toll(1, spent)), "already spent")
    check("toll: one already spent on another case", ok, d)
    check("no refused admission logged a case or drew anything", len(book.requests) == n0, f"{n0} -> {len(book.requests)}")

    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "book.sqlite")
    P4, lab4, book4, shop4, clk4 = lab_with(admit=True, gap=60.0, path=path)
    w4 = lab4.open_account("a4", 1_000_000)
    c4 = w4.sign_owner(unsigned(w4, shop4))
    pl4 = signer_places(P4, lab4.roster, w4.head)
    t1 = toll()
    book4.open_cert_request(c4, pl4[0], 0, t1)
    book4.open_cert_request(c4, pl4[1], 1, toll())
    ok, d = refuses(lambda: book4.open_cert_request(c4, pl4[2], 2, toll()), "case limit")
    check("account limit: a third case in the window is refused (2 per 60 s)", ok, d)
    book4.close()
    book5 = strike.StrikeBook(P4, lab4.roster, clock=clk4, sleep=clk4.sleep, path=path)
    ok, d = refuses(lambda: book5.open_cert_request(c4, pl4[2], 2, toll()), "case limit")
    check("restart: the account's limit is read back from the log", ok, d)
    clk4.t += 61.0
    ok, d = refuses(lambda: book5.open_cert_request(c4, pl4[3], 3, toll(1, t1["id"])), "already spent")
    check("restart: a toll spent before it is still spent", ok, d)
    try:
        book5.open_cert_request(c4, pl4[3], 3, toll())
        ok, d = True, ""
    except Refused as e:
        ok, d = False, str(e)
    check("after the window the account may open a case again", ok, d)
    book5.close()

    P6, lab6, book6, shop6, clk6 = lab_with(admit=True)
    w6 = lab6.open_account("a6", 1_000_000)
    c6 = w6.sign_owner(unsigned(w6, shop6))
    pl6 = signer_places(P6, lab6.roster, w6.head)
    node = pl6[5]
    req = book6.open_cert_request(c6, node, 5, toll())
    clk6.t += P6.strike_window
    book6.publish_randomness(req)
    calls, orig = [], strike.pick_replacement

    def counted(*a, **k):
        calls.append(k.get("epoch"))
        return orig(*a, **k)
    strike.pick_replacement = counted
    try:
        ok, d = refuses(lambda: book6.strike_cert(req, c6, {}), "'no answer' of")
        check("F8: too little testimony is refused before any replacement is ranked", ok and not calls, f"{d}; {len(calls)} ranked")
        e_adm = book6.requests[req]["epoch"]
        other = next(s for s in lab6.roster.epochs[lab6.roster.current()] if s not in pl6 and s != node)
        burn(lab6.roster, [other])
        moved = lab6.roster.current() != e_adm
        msg = strike.no_answer_msg(req, node, head_digest(w6.head))
        keys = lab6.keys if hasattr(lab6, "keys") else None
        testimony = {}
        for s in book6.draw(req):
            ck = lab6.net.checkers.get(s)
            if ck is not None and s != other:
                testimony[s] = ck.sk.sign(msg).signature
        out = book6.strike_cert(req, c6, testimony)
        rep = book6.replaced[node]
        frozen = orig(P6, lab6.roster, w6.head, node, set(), book6.rep_seed(req), epoch=e_adm)
        check("§2.5: the roster moved on after admission, and the replacement is ranked over the frozen epoch",
              moved and calls == [e_adm] and rep == frozen and rep in lab6.roster.epochs[e_adm],
              f"epoch {e_adm} -> {lab6.roster.current()}, ranked over {calls}, rep {rep}")
    finally:
        strike.pick_replacement = orig

    n = sum(o["pass"] for o in OUT)
    print(f"{n} of {len(OUT)} pass, {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "strike_admit_test.json"), "w") as f:
        json.dump({"pass": n, "of": len(OUT), "checks": OUT}, f, indent=1)
    sys.exit(0 if n == len(OUT) else 1)

if __name__ == "__main__":
    main()
