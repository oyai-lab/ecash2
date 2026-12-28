import json, os, sys, tempfile, time
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
from ecash2 import core
from ecash2.core import (Certificate, DoubleSpendCaught, H, Lab, Memory, Params, Refused, Silent, Stall, accept_msg, credit_nullifier,
                         deser, read_notice, ser, signer_places, verifier_places)
SIZES = {"coin": (50, 54), "banknote": (78, 84)}
ERR, OUT, T0 = (Refused, Silent, Stall, DoubleSpendCaught), [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)

def why(f):
    try:
        f()
        return None
    except ERR as e:
        return getattr(e, "why", None) or str(e) or type(e).__name__

class World:

    def __init__(self, size="coin", on=True, k=1, signed=None, rotten=(), memdir=None, off=(), **kw):
        n, m = SIZES[size]
        self.P = Params(n=n, m=m, v=17, u=15, stage1_floor=None, payee_vouch=on, call_timeout=60.0, **kw).off(*off)
        self.lab = Lab(self.P, seats=300, seed=11, memdir=memdir)
        self.a, self.b, self.c = (self.lab.open_account(x, 5_000_000 if x == "alice" else 0) for x in ("alice", "bob", "carol"))
        self.pl = signer_places(self.P, self.lab.roster, self.a.head)
        self.ver = verifier_places(self.P, self.lab.roster, self.a.head)
        self.lab.set_behavior([self.pl[i] for i in rotten], "rotten")
        self.signed = [self.pl[i] for i in signed] if signed is not None else self.pl[m - k:] if k else []
        self.A = None
        if self.signed:
            self.A = self.a.sign_owner(self.a.build([{"payee": self.c.account, "amount": 1_000}], []))
            for s in self.signed:
                g = self.at(s).sign(self.A)
                self.A.sigs[s] = {"serial": g["serial"], "sig": g["sig"]}
        self.B = self.a.pay([{"payee": self.b.account, "amount": 2_000}])

    def at(self, s):
        return self.lab.net.checkers[s]

    def down(self, d):
        self.lab.set_behavior([s for s in self.pl if s not in self.signed][:d], "silent")

    def fold(self, cert=None, to=None):

        w, f = to or self.b, self.lab.credit(cert or self.B, 0)
        f = w.claimed(f)
        bd = w.bind([], [f])
        return w.authorize(f, bd), w.account, bd

    def ask(self, s, cert=None, to=None):
        return self.at(s).consume(*self.fold(cert, to))

    def used(self, s, cert=None):
        return self.at(s).mem.lookup(H("cnul", credit_nullifier(cert or self.B, 0, self.P)))

def with_accept(cert, acc):
    return Certificate(cert.body, cert.sigs, [], None, cert.folds, acc, cert.owner, cert.releases)

def paid(w):

    c = w.b.pay([], [w.lab.credit(w.B, 0)])
    if core.sigs_ok(w.P, w.lab.roster, c) or len(c.accept or ()) < w.P.u:
        raise Stall("certified or accepted only in part")

def liveness():

    for size, (n, m) in SIZES.items():
        s = m - n
        for k, d in ((0, s), (1, s), (s, 1), (2, s - 1), (1, s - 1), (0, s + 1), (1, s + 1)):
            got = []
            for on in (False, True):
                w = World(size, on, k)
                w.down(d)
                got.append(why(lambda: paid(w) if d <= s else w.b.consume_quorum(w.lab.credit(w.B, 0))))
            want = (k + d <= s, d <= s)
            check(f"{size}: {k} signed the payment given up, {d} others down: paid before {want[0]}, with the rule {want[1]}",
                  (got[0] is None, got[1] is None) == want, got)
    for on in (False, True):
        w = World("coin", on, 1, hidden_amounts=True, profile="coin")
        w.down(4)
        r = why(lambda: w.b.pay([], [w.lab.credit(w.B, 0)]))
        check(f"the same with hidden amounts, 1 and 4: rule {'on' if on else 'off'}", (r is None) == on, r)

def complete_only():

    w = World()
    x, acc = w.signed[0], w.B.accept
    good = list(acc.items())
    sign = lambda s, bd: w.at(s).sk.sign(accept_msg(bd)).signature.hex()
    cases = {"none": None, "not a table": [1], "14": dict(good[:14]), "14 and one of another body": dict(good[:14], **{good[14][0]: sign(good[14][0], w.A.digest())}),
             "14 and one moved to another seat": dict(good[:14], **{w.ver[16]: good[0][1]}),
             "14 and 200 strangers": dict(good[:14], **{c.seat: sign(c.seat, w.B.digest()) for c in w.lab.checkers if c.seat not in w.ver}),
             "14 and junk": dict(good[:14], **{good[14][0]: "zz"})}
    for nm, a in cases.items():
        r = why(lambda: w.ask(x, with_accept(w.B, a)))

        rs = [(why(lambda: w.ask(s, with_accept(w.B, a))), w.used(s), w.at(s).mem.lookup(core.vouch_key(w.B.body["old_head"])), w.at(s).mem.notices())
              for s in (x, w.pl[52], w.pl[0])]
        check(f"acceptances: {nm}: refused by any signer, and nothing written", all(q[0] and "not shown to be accepted" in q[0] and q[1:] == (None, None, []) for q in rs), rs)
    check("a later request with 15 goes through", why(lambda: w.ask(x, with_accept(w.B, dict(good[:15])))) is None)
    for off in (("predecessor_acceptance",), ("opening_acceptance",)):
        w = World(off=off)
        r = why(lambda: w.ask(w.signed[0], with_accept(w.B, None)))
        check(f"with {off[0]} switched off the count is still made", r and "not shown to be accepted" in r, r)
    w = World(k=0)
    f = w.b.claimed(w.lab.credit(w.B, 0))
    cert = w.b.pay([], [f, w.lab.wire(w.b.account, 500_000)])
    check("the rule's own count holds for a body with a wire", core.vouch_proof(w.P, w.lab.roster, cert) is None)
    rec, w.lab.roster.wire_consumed = w.lab.roster.wire_consumed, {}
    r1 = core.vouch_proof(w.P, w.lab.roster, cert)
    w.lab.roster.wire_consumed = {q: "00" * 32 for q in rec}
    r2 = core.vouch_proof(w.P, w.lab.roster, cert)
    w.lab.roster.wire_consumed = rec
    check("a wire not recorded, or recorded for another payment: refused", "wire" in (r1 or "") and "wire" in (r2 or ""), (r1, r2))
    w = World(k=0)
    lab, dave = w.lab, w.lab.open_account("dave", 9_000)
    check("an opening counts its acceptances too", core.vouch_proof(w.P, lab.roster, dave.last) is None and
          "only 0" in core.vouch_proof(w.P, lab.roster, with_accept(dave.last, None)))

def evidence_kept():

    for size, (n, m) in SIZES.items():
        for on in (False, True):
            w = World(size, on, signed=[0, m - 1], rotten=[0])
            r = why(lambda: w.b.pay([], [w.lab.credit(w.B, 0)]))
            x, y = w.pl[m - 1], w.pl[0]
            named = [read_notice(w.P, w.lab.roster, *q) for q in w.b.notices.values()]
            if not on:
                check(f"{size}, rule off: the payee ends with no evidence at all", r is None and not named and not w.b.evidence, (r, named))
                continue
            got = w.ask(x)
            kept = [read_notice(w.P, w.lab.roster, *q) for q in w.at(x).mem.notices()]
            check(f"{size}: the approval carries the pair, and it names the one cheat only", [y] == read_notice(w.P, w.lab.roster, *(q.encode() for q in got["notice"])))
            w2 = [q for q in named if q]
            check(f"{size}: the seat that saw it holds it, and the payee too if it asked that seat", r is None and kept == [[y]] and None not in named and all(q == [y] for q in w2), (r, named, kept))
    w = World(signed=[0, 53], rotten=[0])
    w.down(4)
    w.lab.set_behavior([w.pl[0]], "rotten")
    r = why(lambda: w.b.consume_quorum(w.lab.credit(w.B, 0)))
    held = [read_notice(w.P, w.lab.roster, *q) for q in w.b.notices.values()]
    check("a quorum that goes through keeps the notice", r is None and held == [[w.pl[0]]], (r, held))
    w = World(signed=[0, 53], rotten=[0])
    w.down(6)
    w.lab.set_behavior([s for s in w.pl[1:] if s not in w.signed][40:45], "silent")
    r = why(lambda: w.b.consume_quorum(w.lab.credit(w.B, 0)))
    check("a quorum that fails still reports why", "skipped" in (r or ""), r)
    w = World(k=2)
    w.down(3)
    r = why(lambda: w.b.consume_quorum(w.lab.credit(w.B, 0)))
    held = [read_notice(w.P, w.lab.roster, *q) for q in w.b.notices.values()]
    check("a payment lawfully given up: notices that name nobody, least of all who tells", r is None and held and all(q == [] for q in held), (r, held))
    a, b = next(iter(w.b.notices.values()))
    ca = deser(a)
    check("a body nobody's owner signed, one body twice, or junk: not a notice",
          [read_notice(w.P, w.lab.roster, *q) for q in ((a, a), (b"junk", b), (b"[" * 10 ** 5, b), (ser(Certificate(dict(ca.body, fee=1), {}, [], None, None, None, ca.owner)), b))] == [None] * 4)

def once():

    with tempfile.TemporaryDirectory() as d:
        w = World(memdir=d)
        x = w.at(w.signed[0])
        head = H("claim", w.B.body["old_head"]["account"], w.B.body["old_head"]["index"])
        before = x.mem.lookup(head)
        f = w.fold()
        one, two = x.consume(*f), x.consume(*f)
        g = w.b.claimed(w.lab.credit(w.B, 0))
        other = w.b.bind([{"payee": w.c.account, "amount": 10}], [g])
        r = why(lambda: x.consume(w.b.authorize(g, other), w.b.account, other))
        check("the same use is answered the same; another use is refused", one == two and r and "already consumed" in r, r)
        x.mem.close()
        x.mem = Memory(x.mem.path)
        three, r = x.consume(*f), why(lambda: x.consume(w.b.authorize(g, other), w.b.account, other))
        check("the same after a restart, and the notice is still there to send", one == three and "already consumed" in (r or "") and len(x.mem.notices()) == 1, r)
        again = w.a.sign_owner(Certificate(w.B.body, {}, [], w.B.prev))
        again.prev = again.prev or w.A.prev
        r = why(lambda: x.sign(again))
        check("the signer's claim on the head is untouched, and it signs no second body", x.mem.lookup(head) == before and
              "spent by another body" in (r or ""), r)
        got = None
        try:
            x.consume(w.b.authorize(g, other), w.b.account, other)
        except Refused as e:
            got = e.notice
        w.b._keep_notice(got, x.seat, w.B)
        w.b._keep_notice(got, x.seat, w.B)
        check("a use refused because the credit is spent still hands over what the seat saw, once for each place", len(w.b.notices) == 1, got is None)
        w.b.notices.clear()
        w.b._keep_notice(got, x.seat, w.a.last if w.a.last is not w.B else w.b.last)
        w.b._keep_notice([got[0] + " " * w.P.defense_entry_bytes, got[1]], x.seat, w.B)
        w.b._keep_notice(7, x.seat, w.B)
        check("a notice about another payment, one too long, or none at all is not kept", not w.b.notices)
        x.mem.note(b"k", b"1", b"2")
        x.mem.note(b"k", b"3", b"4")
        check("a notice is written once", x.mem.noted(b"k") == (b"1", b"2"))

def crash():

    for what in ("note", "claim"):
        w = World()
        x, f = w.at(w.signed[0]), w.fold()
        real, n = getattr(x.mem, what), []

        def stops(*a, **k):
            r = real(*a, **k)
            n.append(1)
            raise Silent("power")
        setattr(x.mem, what, stops)
        first = why(lambda: x.consume(*f))
        setattr(x.mem, what, real)
        noted = len(x.mem.notices())
        r = x.consume(*f)
        check(f"a crash after the first {what}: no approval without its notice, then both", first and w.used(x.seat) is not None and
              "notice" in r and len(x.mem.notices()) == 1 and noted == (what == "note"), (first, noted))

    w = World()
    x, f = w.at(w.signed[0]), w.fold()
    real = x.mem.note
    x.mem.note = lambda *a: (_ for _ in ()).throw(Silent("power"))
    first = why(lambda: x.consume(*f))
    x.mem.note = real
    poor = with_accept(w.B, dict(list(w.B.accept.items())[:3]))
    r = why(lambda: x.consume(dict(f[0], cert_obj=poor), *f[1:]))
    kept = [max(len(deser(q).accept or ()) for q in n) for n in x.mem.notices()]
    check("a poorer copy shown after a crash does not replace the one it vouched on", first == "power" and r is None and kept == [len(w.B.accept)], (first, r, kept))

def two_certified():

    for mine in (None, "B"):
        for on in (False, True):
            w = World("coin", on, k=0)
            head, seats = w.B.body["old_head"], w.pl
            w.a.head = head
            if w.a.last is w.B:
                w.a.last = w.B.prev
            w.lab.set_behavior([s for s in seats[4:50]] + w.ver, "rotten")
            free = seats[50:]
            D = w.a.sign_owner(w.a.build([{"payee": w.c.account, "amount": 3_000}], []))
            for s in seats[4:]:
                g = w.at(s)
                D.sigs[s] = {"serial": 7, "sig": g._sig(D.digest(), 7).hex()} if s not in free[:1] else None
            D.sigs = {s: q for s, q in D.sigs.items() if q}

            extra = free[0] if mine else seats[0]
            D.sigs[extra] = {"serial": 9, "sig": w.at(extra)._sig(D.digest(), 9).hex()}
            D.accept = {s: w.at(s).sk.sign(accept_msg(D.digest())).signature.hex() for s in w.ver}
            x = seats[1] if mine else free[0]
            one, e = why(lambda: w.ask(x)), None
            try:
                w.ask(x, D, w.c)
            except Refused as err:
                e = err
            if not on:
                if mine is None:
                    check("rule off: a signer that signed neither body lets both be used, and notices nothing", one is None and e is None, (one, e))
                continue
            names = read_notice(w.P, w.lab.roster, *e.evidence[1:]) if e else None
            want = (set(w.B.sigs) & set(D.sigs)) | (set(w.B.accept) & set(D.accept))
            if mine is None:
                check("rule on: it refuses the second, and what it holds names every seat that signed or accepted both, and no other",
                      one is None and set(names or ()) == want and [set(read_notice(w.P, w.lab.roster, *q)) for q in w.at(x).mem.notices()] == [want], (one, e, len(names or ())))
            else:
                check("a signer of the first body that vouched for it refuses the second too, and is not named", one is None and set(names or ()) == want and x not in want and want >= set(seats[4:50]), (one, e, len(names or ())))

def padding():

    size = []
    for pad in (False, True):
        w = World()
        c = w.B
        if pad:
            sg = {s: {"serial": q["serial"], "sig": q["sig"], "x": "y" * 1000} for s, q in c.sigs.items()}
            sg |= {f"z{i}": {"serial": 1, "sig": "00" * 64} for i in range(2000)}
            acc = {s: " " * 500 + q for s, q in c.accept.items()} | {f"z{i}": "00" * 64 for i in range(2000)}
            c = Certificate(c.body, sg, ["s1"] * 5000, None, c.folds, acc, {k: c.owner[k] + " " * 9000 if k == "sig" else c.owner[k] for k in c.owner} | {"p": "q" * 9000}, None)
        x = w.at(w.signed[0])
        r = why(lambda: w.ask(x.seat, c))
        rows = x.mem.notices()
        size.append(None if r else (len(rows), sum(len(q) for t in rows for q in t)))
        for _ in range(3):
            why(lambda: w.ask(x.seat, c))
        check(f"{'padded' if pad else 'plain'} certificate, four requests: one notice", len(x.mem.notices()) == 1, r)
    check("the notice is as long with 4,000 made-up entries as without", size[0] == size[1] and size[0], size)
    return {"notice_bytes_coin_open": size[0][1]}

def left_long_ago():

    P = Params(n=10, m=12, v=5, u=4, stage1_floor=None)
    lab = Lab(P, seats=60, seed=5)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    e, s = a.head["epoch"], signer_places(P, lab.roster, a.head)[0]
    old = lab.net.checkers[s]
    lab.eject([s])
    last = None
    while lab.roster.current() < e + P.lifetime + P.closing_window + 1:
        lab.tick()
        q = [a.sign_owner(a.build([{"payee": b.account, "amount": x}], [])) for x in (1_000, 2_000)]
        for c in q:
            c.sigs = {s: {"serial": 1, "sig": old._sig(c.digest(), 1).hex()}}
        if core.lifetime_ok(P, lab.roster, q[0].body) is None and core.conflict_signers(P, lab.roster, *q) == [s]:
            last = lab.roster.current() - e
    check("a key replaced in the next epoch still proves guilty by two signatures dated 66 epochs later, and not after", last == P.lifetime + P.closing_window, last)
    return {"last_epoch_a_departed_key_signs": last}

def own_place():

    for on in (False, True):
        w = World(k=0, off=() if on else ("approve_own_place",))
        s = next(c.seat for c in w.lab.checkers if c.seat not in w.pl + w.ver)
        h = w.B.body["old_head"]
        r = why(lambda: w.at(s).approve(*w.fold()))
        row = w.at(s).mem.lookup(H("vhead", h["account"], h["index"]))
        check(f"a stranger to the head asked to approve its credit, safeguard {'on: refused, no row' if on else 'off: it answers, and keeps a row'}",
              (r == "not a verifier of the paying head" and row is None) if on else (r is None and row is not None), (r, row is None))

def request_size():

    real = core.ser
    for on in (False, True):
        w = World(k=0, off=() if on else ("entry_size",))
        (fold, *who), seen = w.fold(), []
        big, loop = "00" * 3_000_000, []
        loop.append(loop)
        seat, ver = w.at(w.pl[0]), w.at(w.ver[0])
        B = fold["cert_obj"]
        fat = core.Certificate(dict(B.body, more=big), B.sigs, B.skips, B.prev, B.folds, B.accept, B.owner, B.releases)
        doors = [lambda: seat.sign(fat), lambda: ver.accept(fat), lambda: seat.abandon(fat.body, fat.owner),
                 lambda: seat.consume(dict(fold, cert_obj=fat), *who), lambda: ver.approve(dict(fold, more=big), *who)]
        core.ser = lambda c: seen.append(1) or real(c)
        try:
            got = [why(d) for d in doors]
        finally:
            core.ser = real
        if on:
            got += [why(lambda: ver.approve(dict(fold, more=loop), *who)),
                    why(lambda: ver.approve(dict(fold, more=1 << 20_000_000), *who)), why(lambda: seat.recommit(fat.body))]
            deep = []
            for _ in range(200_000):
                deep = [deep]
            got += [why(lambda: ver.approve(dict(fold, more=deep), *who))]
            bare = World(k=0, off=("entry_snapshot",))
            got += [why(lambda: bare.at(bare.ver[0]).approve(dict(bare.fold()[0], more=big), *bare.fold()[1:]))]
            while deep:
                deep = deep.pop()
        check(f"6 MB sent to five doors, safeguard {'on: refused, nothing written out; also a list inside itself, one 200,000 deep, a huge number, a second commitment, and with the copy at entry off' if on else 'off: it is copied'}",
              (set(got) == {"the request is too large"} and not seen) if on else ("the request is too large" not in got and seen), (set(got), len(seen)))
        if on:
            w.P.request_bytes = 30_000
            r = why(lambda: w.b.pay([], [w.lab.credit(w.B, 0)]))
            check("a wallet does not begin a payment that could outgrow the limit on its way", r == "the request is too large" and w.used(w.pl[0]) is None, r)
            w.P.request_bytes = Params().request_bytes
            check("the true credit is approved by the same seats", why(lambda: seat.consume(fold, *who)) is None and why(lambda: ver.approve(fold, *who)) is None)

def long_history():

    for on in (False, True):
        w = World(k=0)
        w.P.request_bytes, w.P.forward_bytes = 240_000, 60_000 if on else 10 ** 9
        who, cert, stop, i = [w.b, w.c, w.a], w.B, None, 0
        while stop is None and i < 30:
            me, to = who[i % 3], who[(i + 1) % 3]
            f = [w.lab.credit(cert, 0)]
            stop = why(lambda: me.pay([{"payee": to.account, "amount": 1_000}], f))
            if stop is None:
                cert, i = me.last, i + 1
        if not on:
            check("without the limit, a payee ends up with a credit it can't even take in alone", stop == "the request is too large" and
                  why(lambda: me.pay([], f)) == stop, (i, stop))
            continue
        check("with it, the wallet is told to take the credit in first", "take them in first" in str(stop), (i, stop))
        check("it does, and pays on", why(lambda: me.pay([], f)) is None and why(lambda: me.pay([{"payee": to.account, "amount": 1_000}], [])) is None)
        check("and its payee can use that payment", why(lambda: to.pay([], [w.lab.credit(me.last, 0)])) is None)

def padded():

    blanks, short = " " * 5_000_000, core.one_hex

    def pads(seat, what):
        real = getattr(seat, what)

        def longer(*a, **k):
            out = dict(real(*a, **k))
            out["sig"] = out["sig"][:2] + blanks + out["sig"][2:]
            return out
        setattr(seat, what, longer)
    w = World(k=0)
    for s in w.ver[:1]:
        pads(w.at(s), "approve")
    core.one_hex = lambda t: t
    try:
        r = why(lambda: paid(w))
    finally:
        core.one_hex = short
    check("kept as sent, one padded approval stops the payee with the credit already reserved", r is not None and w.used(w.pl[0]) is not None, r)
    w = World(k=0)
    for what, seats in (("consume", w.pl[:1]), ("approve", w.ver[:1])):
        for s in seats:
            pads(w.at(s), what)
    mine = w.b.head
    for s in signer_places(w.P, w.lab.roster, mine)[:1]:
        pads(w.at(s), "sign")
    for s in verifier_places(w.P, w.lab.roster, mine)[:1]:
        pads(w.at(s), "accept")
    r = why(lambda: paid(w))
    size = len(ser(w.b.last))
    check("a signature padded by a signer and a verifier of either head: the credit is used, and what is kept stays small", r is None and size < 200_000, (r, size))
    r = why(lambda: w.b.pay([{"payee": w.c.account, "amount": 5}], []))
    check("and the account's next payment goes through", r is None, r)
    w = World(k=0)
    s0 = next(iter(w.B.sigs))
    fat = Certificate(w.B.body, {s: dict(v, sig=v["sig"] + (blanks if s == s0 else "")) for s, v in w.B.sigs.items()}, w.B.skips, w.B.prev, w.B.folds, w.B.accept, w.B.owner, w.B.releases)
    r = why(lambda: w.b.pay([], [w.lab.credit(fat, 0)]))
    check("a payer who hands over such a certificate does not stop the payee either", r is None and len(ser(w.b.last)) < 200_000, r)
    body = w.a.build([{"payee": w.c.account, "amount": 1_000}], []).body
    pads(w.at(signer_places(w.P, w.lab.roster, w.a.head)[0]), "abandon")
    rel = w.a.abandon(body)
    check("nor does a padded signature that gives a payment up", len(core.canon(rel["sigs"])) < 20_000, len(core.canon(rel["sigs"])))

def better_notice():

    w = World(signed=[0, 53], rotten=[0])
    x = w.at(w.pl[53])
    got = w.ask(x.seat)["notice"]
    a, b = (deser(q.encode()) for q in got)
    A = a if a.digest() == w.A.digest() else b
    empty = [ser(core.evidence_cert(w.P, w.lab.roster, Certificate(A.body, {x.seat: A.sigs[x.seat]}, [], owner=A.owner))), ser(w.B)]
    names = lambda: read_notice(w.P, w.lab.roster, *next(iter(w.b.notices.values())))
    w.b.notices.clear()
    w.b._keep_notice(empty, x.seat, w.B)
    first = names()
    w.b._keep_notice(got, x.seat, w.B)
    then = names()
    w.b._keep_notice(empty, x.seat, w.B)
    check("a notice that names a cheat takes the place of one that named nobody, and not the other way", (first, then, names(), len(w.b.notices)) == ([], [w.pl[0]], [w.pl[0]], 1), (first, then, names()))

def counts():

    ok, rows = True, {}
    for nm, need, of in (("coin signers", 50, 54), ("banknote signers", 78, 84), ("verifiers", 15, 17)):
        spend = [r for r in range(of + 1) if any(r + a >= need and r + b >= need for a in range(of - r + 1) for b in (of - r - a,))]
        rows[nm] = spend[0]
        ok &= spend[0] == 2 * need - of
    check("two uses need 46 of 54, 72 of 84 and 13 of 17 rotten; from there on the honest seats can be split so that none sees both",
          ok and rows == {"coin signers": 46, "banknote signers": 72, "verifiers": 13}, rows)
    P = Params()
    return {"unseen_split_from": rows, "epochs_after_a_key_leaves_that_it_can_still_cheat_unseen":
            {"last new head": P.lifetime + P.closing_window, "its credit folds": P.fold_window, "answer": P.defense_period,
             "total": P.lifetime + P.closing_window + P.fold_window + P.defense_period, "unbond_epochs_today": P.unbond_epochs}}

if __name__ == "__main__":
    ONLY = sys.argv[1:]
    for f in [q for q in (own_place, request_size, long_history, padded, better_notice, complete_only, evidence_kept, once, crash, two_certified, liveness) if not ONLY or q.__name__ in ONLY]:
        f()
    figures = {**padding(), **left_long_ago(), **counts()}
    ok = all(q["pass"] for q in OUT)
    json.dump({"all_pass": ok, "checks": len(OUT), "figures": figures, "seconds": round(time.time() - T0, 1), "rows": OUT},
              open(os.path.join(R, "results", "payee_vouch_test.json"), "w"), indent=1)
    print("ALL PASS" if ok else "SOME FAILED", len(OUT), "checks", figures, f"{time.time() - T0:.0f} s")
    sys.exit(not ok)
