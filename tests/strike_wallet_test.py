import json, os, sys, time
from dataclasses import replace
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import (H, Certificate, Lab, Params, Refused, Silent, Stall, acceptance_ok, head_digest, sigs_ok,
                         signer_places, valid_signers, verifier_places)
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

def lab_with(on=True, seed=7):
    P = Params(n=50, m=54, v=17, u=15, strike=on, strike_draw=120, strike_need=61, strike_gap=0.0,
               batch_signatures=os.environ.get("ECASH2_BATCH_SIGS") == "1")
    lab = Lab(P, seats=300, seed=seed)
    clk = FakeClock()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep) if on else None
    if book is not None:
        book.waited = clk
    shop = lab.open_account("shop", 0)
    return P, lab, book, shop

def quiet(lab, w, k, behavior="silent", others=()):

    places = signer_places(lab.P, lab.roster, w.head)
    vps = set(verifier_places(lab.P, lab.roster, w.head))
    pick = [s for s in places if s not in vps and s not in others][-k:]
    lab.set_behavior(pick, behavior)
    return pick

def snap(c):
    return Certificate(c.body, dict(c.sigs), list(c.skips), c.prev, c.folds, c.accept, c.owner, c.releases)

def main():

    P0, lab0, _, shop0 = lab_with(on=False)
    w0 = lab0.open_account("a0", 1_000_000)
    quiet(lab0, w0, 5)
    ok, d = refuses(lambda: w0.pay([{"payee": shop0.account, "amount": 10_000}]), "")
    check("switch off: five silent places of 54 (four spares) stall the payment", ok, d)
    check("switch off: no seat burned", not lab0.roster.tombstoned, sorted(lab0.roster.tombstoned))

    P, lab, book, shop = lab_with(on=True)
    w = lab.open_account("a1", 1_000_000)
    h = dict(w.head)
    places = signer_places(P, lab.roster, h)
    silent = quiet(lab, w, 5)
    e0 = lab.roster.current()
    cert, got = strike.pay(w, book, [{"payee": shop.account, "amount": 10_000}])
    check("one place struck, the first silent one in place order", list(got) == [silent[0]], got)
    check("F1: the wallet waited out the whole 60 s ping window before the strike", book.waited.slept >= P.strike_window,
          f"{book.waited.slept} s of {P.strike_window}")
    node, rep = silent[0], got.get(silent[0])
    check("the struck node is burned; a new epoch opened", node in lab.roster.tombstoned and lab.roster.current() == e0 + 1,
          f"epoch {e0} -> {lab.roster.current()}")
    check("the slot is recorded paid for this payment's body", book.paid.get(head_digest(h)) == cert.digest())
    check("the certificate checks: 50 of 50 with the replacement counted as the struck place",
          sigs_ok(P, lab.roster, cert) is None and node in valid_signers(P, lab.roster, cert)
          and rep not in valid_signers(P, lab.roster, cert), len(valid_signers(P, lab.roster, cert)))
    check("the replacement holds no place of the head", rep not in places and rep not in verifier_places(P, lab.roster, h))
    check("its verifiers accepted it (dated before its own strike's burn, allowed for this body only)",
          getattr(w, "accept_error", None) is None and acceptance_ok(P, lab.roster, cert) is None, getattr(w, "accept_error", None))
    check("the replacement's durable claim holds this body for the head (D in core)",
          lab.net.checkers[rep].mem.lookup(strike.H("claim", h["account"], h["index"]))[0] == cert.digest())
    try:
        c2, got2 = strike.pay(w, book, [{"payee": shop.account, "amount": 5_000}])
        nxt = sigs_ok(P, lab.roster, c2) is None and getattr(w, "accept_error", None) is None
        d = f"{len(got2)} struck for it"
    except Exception as x:
        nxt, d = False, repr(x)
    check("the next payment from the new head goes through", nxt, d)

    B = Certificate(dict(cert.body, fee=cert.body["fee"] + 1), {}, list(cert.skips), cert.prev, cert.folds, None, None,
                    cert.releases)
    w.sign_owner(B)
    ok, d = refuses(lambda: lab.net.checkers[rep].sign(B, for_node=node), "(R)")
    check("R: the replacement refuses another body of the same head, owner-signed", ok, d)
    lab.set_behavior([silent[4]], "honest")
    ok, d = refuses(lambda: lab.net.checkers[silent[4]].sign(B), "(O)")
    check("O at a place: a place that never signed refuses another body once the slot is recorded paid", ok, d)

    slot = head_digest(h)
    pc = lab.net.checkers[silent[3]]
    lab.set_behavior([silent[3]], "honest")
    paid, keep_hook = book.paid[slot], pc.pre_claim
    pc.pre_claim = lambda amount: book.paid.__setitem__(slot, B.digest())
    ok, d = refuses(lambda: pc.sign(snap(cert)), "(O)")
    pc.pre_claim, book.paid[slot] = keep_hook, paid
    check("F6: O at the claim itself: a paid record for another body landing after the first check stops the claim", ok, d)
    check("F6: and that place's durable record stays empty for the head",
          pc.mem.lookup(H("claim", h["account"], h["index"])) is None)

    def drop_book(amount):
        lab.roster.strike_book = None
    pc.pre_claim = drop_book
    ok, d = refuses(lambda: pc.sign(snap(cert)), "(O, F6)")
    pc.pre_claim, lab.roster.strike_book = keep_hook, book
    check("F6: switch on and no roster record to read at the claim: refused, not signed", ok, d)
    a = pc.sign(snap(cert))
    check("F6 control: with the record in place the same place signs the recorded body", isinstance(a, dict) and "sig" in a)
    other = next(s for s in lab.roster.epochs[-1] if s not in places and s != rep and s not in lab.roster.tombstoned)
    ok, d = refuses(lambda: lab.net.checkers[other].sign(snap(cert), for_node=node), "(R)")
    check("a seat that is not the replacement cannot sign for the struck place", ok, d)
    ok, d = refuses(lambda: lab.net.checkers[rep].sign(snap(cert), for_node=silent[1]), "not struck")
    check("the replacement cannot sign for a place not struck in the slot", ok, d)
    ok, d = refuses(lambda: lab.net.checkers[rep].sign(snap(cert), for_node=places[0]), "not struck")
    check("nor for a place of the head that signed", ok, d)
    ok, d = refuses(lambda: lab.net.checkers[places[0]].sign(snap(cert), for_node=node), "not a replacement")
    check("a place of the head cannot also sign as a replacement", ok, d)
    rc = lab.net.checkers[rep]
    keep, rc.P = rc.P, replace(rc.P, strike=False)
    ok, d = refuses(lambda: rc.sign(snap(cert), for_node=node), "off")
    rc.P = keep
    check("switch off at the replacement: refused", ok, d)

    lab.set_behavior([s for s in silent if s not in lab.roster.tombstoned], "honest")
    w2 = lab.open_account("a2", 1_000_000)
    s2 = quiet(lab, w2, 4)
    loud = quiet(lab, w2, 1, behavior="refuse_sign", others=s2)[0]
    places2 = signer_places(P, lab.roster, w2.head)
    first = min(s2 + [loud], key=places2.index)
    try:
        c3, got3 = strike.pay(w2, book, [{"payee": shop.account, "amount": 10_000}], skip_refusers=True)
        ok3 = sigs_ok(P, lab.roster, c3) is None and loud not in got3 and len(got3) == 1
        d = f"struck {list(got3)}; loud first in order: {first == loud}"
    except Exception as x:
        ok3, d = False, repr(x)
    check("A: a place that refuses but answers its ping is never struck; a silent one is", ok3 and
          loud not in lab.roster.tombstoned, d)

    lab.set_behavior([loud], "honest")

    w3 = lab.open_account("a3", 1_000_000)
    s3 = quiet(lab, w3, 7)
    ok, d = refuses(lambda: strike.pay(w3, book, [{"payee": shop.account, "amount": 10_000}]), "after strikes")
    check("C: seven silent (three past the spares) stall: the cap is two strikes", ok, d)
    burned3 = [s for s in s3 if s in lab.roster.tombstoned]
    check("C: none struck, since two strikes could not complete the slot", not burned3, burned3)

    w4 = lab.open_account("a4", 1_000_000)
    s4 = quiet(lab, w4, 5)
    keep_s1 = strike.stage1_applies
    strike.stage1_applies = lambda *a: True
    try:
        ok, d = refuses(lambda: strike.pay(w4, book, [{"payee": shop.account, "amount": 10_000}]), "after strikes")
    finally:
        strike.stage1_applies = keep_s1
    check("F3: stage one: the payment stalls with no strike", ok, d)
    burned4 = [s for s in s4 if s in lab.roster.tombstoned]
    check("F3: no node burned for a body its replacement could not sign", not burned4, burned4)

    lab.set_behavior([x for x in s2 + s3 + s4 if x not in lab.roster.tombstoned], "honest")
    w5 = lab.open_account("a5", 1_000_000)
    quiet(lab, w5, 5)
    keep_fill, keep_sc, caught, reps = strike.fill, book.strike_cert, [], []

    def sc(req_id, cert, testimony):
        out = keep_sc(req_id, cert, testimony)
        reps.append(book.replaced[out["node"]])
        lab.set_behavior([reps[-1]], "silent")
        return out
    book.strike_cert = sc
    strike.fill = lambda wal, b, c: (caught.append(c), keep_fill(wal, b, c))[1]
    try:
        ok, d = refuses(lambda: strike.pay(w5, book, [{"payee": shop.account, "amount": 10_000}]), "after strikes")
    finally:
        strike.fill, book.strike_cert = keep_fill, keep_sc
    check("F10 setup: two struck, both replacements silent: the first try stalls", ok and len(reps) == 2, f"{d}; {len(reps)}")
    lab.set_behavior(reps, "honest")
    burned_before = set(lab.roster.tombstoned)
    try:
        got5 = strike.fill(w5, book, caught[-1])
        ok5 = sigs_ok(P, lab.roster, caught[-1]) is None
        d = f"filled {len(got5)}; {sigs_ok(P, lab.roster, caught[-1])}"
    except Exception as x:
        ok5, d = False, repr(x)
    check("F10: the retry asks the assigned replacements first and the slot fills", ok5, d)
    check("F10: no further node burned on the retry", set(lab.roster.tombstoned) == burned_before,
          sorted(set(lab.roster.tombstoned) - burned_before))

    npass = sum(o["pass"] for o in OUT)
    print(f"{npass} of {len(OUT)} pass, {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "strike_wallet_test.json"), "w") as f:
        json.dump({"pass": npass, "of": len(OUT), "seconds": round(time.time() - T0, 1), "checks": OUT}, f, indent=1)
    sys.exit(0 if npass == len(OUT) else 1)

if __name__ == "__main__":
    main()
