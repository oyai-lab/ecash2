import json, os, random, sys, tempfile, threading, time
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
from ecash2 import bls, core, hidden, invariants, onepass as op
from ecash2.core import H, Lab, Params, Refused, Silent, Stall

U, DIR, RES = 1_000_000, tempfile.mkdtemp(), []
FROM = 5
ERR = (*op.BAD, Silent, Stall)

class World:
    def __init__(self, seed=3, accounts=2, prof="coin", q=(10, 12, 5, 4), seats=60, unit=U, stake=22_000_000_000, watch=False,
                 loose=(), switch=True, honest_wallets=False, **kw):
        n, m, v, u = q
        self.P = Params(n=n, m=m, v=v, u=u, hidden_amounts=True, compact_proofs=True, profile=prof, stage1_floor=None,
                        call_timeout=600.0, query_timeout=300.0, batch_signatures=True, onepass_warm=0, onepass_from=FROM, **kw)
        self.lab = Lab(self.P, seats=seats, seed=seed, stake=stake)
        if watch:
            invariants.attach(self.lab)
        self.net, self.unit = op.Net(self.lab), unit
        self.V = self.net.V
        self.w = [self.lab.open_account(f"a{i}", 8 * unit) for i in range(accounts)]
        self.p = [op.Payer(self.net, w, ":memory:") for w in self.w]
        if switch:
            self.lab.tick(FROM)
            for p in self.p:
                p.ready(p.w.pay([], []))
        self.V.loose |= set(loose)
        if not honest_wallets:
            for p in self.p:
                p.check = lambda b, key: None

    def pay(self, i, j, amount=None, credit=None, **k):
        return op.pay(self.net, self.p[i], self.w[j].account, amount or self.unit, credit, **k)

    def credit(self, pk, j):
        c = op.Credit(self.V, pk)
        c.check(self.V, self.w[j])
        return c

    def seats(self, head, act):
        return op.places(self.V, head, act)

    def place(self, head, order):

        R = self.lab.roster
        rest = sorted(set(R.epochs[head["epoch"]]) - set(order))

        R._ranked[("signers", core.head_seed(self.P, head), head["epoch"], core.lot_bound(self.P, R, head))] = list(order) + rest

    def key(self, s):
        return self.net.seat(s).key()

    def outsider(self, *heads):

        used = {s for h in heads for a in ("sign", "accept") for s in self.seats(h, a)}
        return next(s for s in sorted(self.lab.net.checkers) if s not in used and self.lab.net.checkers[s].behavior != "silent")

def why(f):
    try:
        f()
    except ERR as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def check(name, ok, detail=""):
    RES.append({"name": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail != "" else ""), flush=True)

def on_off(name, guard, attack):

    a, b = attack(()), attack((guard,))
    check(f"{name} ({guard})", a is not None and b is None, f"with it: {a}; without it: {'works' if b is None else b}")

def payments():
    w = World(watch=True, accounts=4)
    rnd, left, fees, n = random.Random(9), {i: [] for i in range(4)}, 0, 0
    start = sum(a.bal_open.v + a.fc_open.v for a in w.w)
    counts = set()
    for _ in range(30):
        i = rnd.randrange(4)
        j = rnd.choice([k for k in range(4) if k != i])
        cr = left[i].pop() if left[i] and rnd.random() < .7 else None
        amount = rnd.randrange(1_000, 900_000)
        if w.w[i].balance() < amount + 10_000:
            continue
        fees += core.fee_for(w.P, [{"payee": w.w[j].account, "amount": amount}], w.w[i].rate())
        pk, mix = w.pay(i, j, amount, cr)
        counts.add(tuple(c for _, c in mix.sent))
        left[j].append(w.credit(pk, j))
        n += 1
    held = sum(a.bal_open.v + a.fc_open.v for a in w.w) + sum(c.check(w.V, w.w[j])[0] for j in left for c in left[j])
    check("random payments among four accounts, every seat guarded: value is conserved", held + fees == start, f"{n} payments")
    check("every one of them took 14 + 1 + 4 = 19 messages", counts == {(14, 1, 4)}, counts)

    h, r = w.w[0].head, w.outsider(w.w[0].head)
    first = w.lab.net.checkers[w.seats(h, "sign")[0]]
    _, _, peer, _ = asks(w, 0, 1, 1000, None, r)
    w.net.seat(first.seat).sign(peer, w.key(r))
    first.mem, first.open = core.Memory(":memory:"), {}
    w.p[0]._put(pending=None)
    w.w[0]._hbuilt = {}
    _, _, peer, _ = asks(w, 0, 1, 2000, None, r)
    try:
        w.net.seat(first.seat).sign(peer, w.key(r))
        stopped = None
    except invariants.Violation as e:
        stopped = e.inv
    check("a seat that lost its store is stopped by its guard, not made to cheat", stopped == "I1")

def sizes(full):
    rows = {}
    for nm, q, unit, stake in (("coin", (50, 54, 17, 15), U, 22_000_000), ("banknote", (78, 84, 17, 15), 20 * U, 4_000_000_000))[:2 * full]:
        w = World(prof=nm, q=q, seats=120, unit=unit, stake=stake)
        pk, _ = w.pay(0, 1)
        w.net.bytes.clear()
        w.net.calls.clear()
        t = time.time()
        _, mix = w.pay(1, 0, unit // 2, w.credit(pk, 1))
        rows[nm] = {"messages": dict(mix.sent), "total": mix.count(), "seat_to_seat_bytes": sum(w.net.bytes.values()),
                    "bytes_by_round": dict(w.net.bytes), "calls_by_round": dict(w.net.calls), "seconds_on_2_cores": round(time.time() - t, 2)}
        check(f"full size, {nm}: {q[0]} of {q[1]} signers, 15 of 17 verifiers, 19 messages", mix.count() == 19, rows[nm])
        pk, _ = w.pay(0, 1)
        b, one = w.p[1].prepare(w.w[0].account, unit // 2, w.credit(pk, 1), w.outsider(w.w[1].head)), 1 + 64 + 96 + w.V.nb + op.spend_len(w.V)
        top = len(b) - 2 * w.V.rec + 2 * (4 + op.CERT_MAX) + op.DEAD * one + op.QUIT_MORE
        rows[nm].update(request_bytes=len(b), spend_len=op.spend_len(w.V), request_with_4_given_up=len(b) + op.DEAD * one, longest=top, one_send=op.SEND_MAX)
        check(f"{nm}: two of today's certificates at their limit, four payments given up and a giving up fit one send", top <= op.SEND_MAX, (top, op.SEND_MAX))
        prof = hidden.PROFILES[nm]
        check(f"{nm}: one proof length in every band", len({op.compact.proof_size(hidden._widths(prof, 1, b, False))
                                                          for b in (prof.bands or [None])}) == 1)
    return rows

def asks(w, i, j, amount=None, credit=None, runner=None):

    runner = runner or w.outsider(w.w[i].head)
    b = w.p[i].prepare(w.w[j].account, amount or w.unit, credit, runner)
    d = op.read_request(w.V, b, w.key(runner), "runner")
    return runner, b, op.peer_form(b), d

def copied(loose):
    w = World(loose=loose)
    runner, b, peer, d = asks(w, 0, 1)
    thief = next(s for s in w.lab.net.checkers if s != runner)
    return why(lambda: w.net.seat(w.seats(w.w[0].head, "sign")[0]).sign(peer, w.key(thief)))

def altered():
    w = World()
    pk, _ = w.pay(0, 1)
    runner, b, peer, d = asks(w, 1, 0, 5000, w.credit(pk, 1))
    k, s = w.key(runner), w.net.seat(w.seats(w.w[1].head, "sign")[0])
    use, cs = op.use_packet(d), w.net.seat(w.seats(d["credit"]["ref"], "consume")[0])
    flip = lambda q, i: q[:i] + bytes([q[i] ^ 1]) + q[i + 1:]
    rr = w.net.seat(runner)
    ok = [why(lambda: op.read_request(w.V, flip(b, i), k, "runner")) for i in range(0, len(b), 41)]
    ok += [why(lambda: cs.use(flip(use, i), k)) for i in range(0, len(use), 41)]
    ok += [why(lambda: op.Credit(w.V, flip(pk, i)).check(w.V, w.w[1])) for i in range(0, len(pk), 23)]
    ok += [why(lambda: op.read_request(w.V, q, k, "runner")) for q in (b[:-1], b + b"\0", peer, b"")]
    ok += [why(lambda: s.sign(b, k)), why(lambda: s.sign(peer, k))]
    check("altered, cut, extended or misdirected bytes are refused", all(ok), f"{len(ok)} kinds")
    check("the untouched request still goes through", why(lambda: rr.run(b)) is None)

def grant_hash():
    w = World()
    pk, _ = w.pay(0, 1)
    _, _, _, d = asks(w, 1, 0, 5000, w.credit(pk, 1))
    use, ref = op.use_packet(d), op.ref_of(d["body"]["old_head"])
    check("the credit's seats can't match the grant to a head they guess", d["gh"] in use and H("grant-head", op.spent(ref), d["bd"]) !=
          d["gh"] and d["bd"] not in use and op.salt_of(d["body"]) not in use)

def head_twice():
    w = World()
    runner, b, _, d = asks(w, 0, 1)
    w.net.seat(runner).run(b)
    w.p[0]._put(pending=None)
    w.w[0]._hbuilt = {}
    r2, b2, _, d2 = asks(w, 0, 1, 2 * U)
    got = why(lambda: w.net.seat(r2).run(b2))
    ones = [w.lab.net.checkers[s].mem.lookup(H("claim", d["body"]["old_head"]["account"], d["body"]["old_head"]["index"]))
            for s in w.seats(d["body"]["old_head"], "sign")]
    check("one head, two payments: the second is refused, and no seat's store holds it", got is not None and
          {r[0] for r in ones if r} == {d["bd"]}, got)

def rotten_quorum():

    w = World()
    h = w.w[0].head
    sp, vp = w.seats(h, "sign"), w.seats(h, "accept")
    bad = sp[:8] + vp[:3]
    w.lab.set_behavior(bad, "rotten")
    recs = []
    for k, (off_s, off_v) in enumerate(((sp[8:10], vp[3:4]), (sp[10:], vp[4:]))):
        w.lab.set_behavior(off_s + off_v, "silent")
        runner, b, _, d = asks(w, 0, 1, (k + 1) * U)
        recs.append((d["body"], w.net.seat(runner).run(b)[2:]))
        w.lab.set_behavior(off_s + off_v, "honest")
        w.p[0]._put(pending=None)
        w.w[0]._hbuilt = {}
    nb = 96 + w.V.nb
    A, B = [(bytes([6, 1]) + op.opening(q) + r[:nb], bytes([6, 2]) + op.opening(q) + r[nb:]) for q, r in recs]
    s, v = op.conflict(w.V, A[0], B[0]), op.conflict(w.V, A[1], B[1])
    reg = w.lab.roster.epochs[h["epoch"]]
    check("two receipts for one head name the seats that signed both, and only those",
          {q[0] for q in s} == set(sp[:8]) and {q[0] for q in v} == set(vp[:3]) and all(q[2] == reg[q[0]] for q in s + v), (len(s), len(v)))
    check("one payment is no conflict with itself", not op.conflict(w.V, A[0], A[0]) and not op.conflict(w.V, A[0], A[1]))

def vouched_twice(loose):

    w = World(loose=loose)
    h = w.w[0].head
    sp, vp = w.seats(h, "sign"), w.seats(h, "accept")
    w.lab.set_behavior(sp[:8] + vp[:3], "rotten")
    x, uses = w.net.seat(sp[10]), []
    for k, off in enumerate((sp[8:10] + vp[3:4], sp[10:] + vp[4:])):
        w.lab.set_behavior(off, "silent")
        runner, b, _, d = asks(w, 0, 1, (k + 1) * U)
        uses.append((d["body"], w.net.seat(runner).run(b)[2:]))
        w.lab.set_behavior(off, "honest")
        w.p[0]._put(pending=None)
        w.w[0]._hbuilt = {}
    got = None
    for body, rec in uses:
        runner, _, _, d = asks(w, 1, 0, 5000, w.credit(op.payee_packet(body, rec), 1))
        w.p[1]._put(pending=None)
        w.w[1]._hbuilt = {}
        try:
            x.use(op.use_packet(d), w.key(runner))
        except Refused as e:
            got = e
    if got is None:
        return None
    named = [(n[0][1], {q[0] for q in op.read_note(w.V, *n)}) for n in x.c.mem.notices()]
    want = [(1, set(sp[:8])), (2, set(vp[:3])), (3, set())]
    check("what it wrote down names the eight signers and the three verifiers that cheated, and nobody else; the runner is told nothing",
          sorted(named, key=lambda q: q[0]) == want and got.evidence is None, (named, got.evidence))
    return got.why

def verifier_saw_two():

    w = World()
    h = w.w[0].head
    sp, vp = w.seats(h, "sign"), w.seats(h, "accept")
    w.lab.set_behavior(sp[:8] + vp[:3], "rotten")
    uses = []
    for k, off in enumerate((sp[8:10] + vp[3:4], sp[10:] + vp[4:])):
        w.lab.set_behavior(off, "silent")
        runner, b, _, d = asks(w, 0, 1, (k + 1) * U)
        uses.append((d["body"], w.net.seat(runner).run(b)[2:]))
        w.lab.set_behavior(off, "honest")
        w.p[0]._put(pending=None)
        w.w[0]._hbuilt = {}
    v, says = w.net.seat(vp[3]), []
    for body, rec in reversed(uses):
        runner, _, _, d = asks(w, 1, 0, 5000, w.credit(op.payee_packet(body, rec), 1))
        w.p[1]._put(pending=None)
        w.w[1]._hbuilt = {}
        says.append(why(lambda: v.use(op.use_packet(d), w.key(runner))))
    named = sorted(([q[0] for q in op.read_note(w.V, *n)] for n in v.c.mem.notices()), key=len)
    check("an honest verifier shown both receipts refuses one, and what it wrote down names the three verifiers and the eight signers that cheated",
          says[0] is None and "already spent" in (says[1] or "") and named == [sorted(vp[:3]), sorted(sp[:8])], (says, named))

def no_rows():

    w = World(accounts=3)
    cr = w.credit(w.pay(0, 1)[0], 1)
    r = w.outsider(cr.ref)
    _, _, peer, d = asks(w, 1, 0, 5000, cr, r)
    use, k = op.use_packet(d), w.key(r)
    count = lambda s: w.lab.net.checkers[s].mem.db.execute("SELECT count(*) FROM claim").fetchone()[0]
    far = next(s for s in sorted(w.lab.net.checkers) if s != r and s not in w.seats(cr.ref, "sign") + w.seats(cr.ref, "accept") +
               w.seats(w.w[1].head, "sign") + w.seats(w.w[1].head, "accept"))
    was = count(far)
    says = [why(lambda: w.net.seat(far).use(use, k)), why(lambda: w.net.seat(far).sign(peer + os.urandom(w.V.rec), k))]
    check("a seat that serves neither head refuses, and keeps no row", says[0] == "not a seat of the credit's head" and says[1] == "not a signer of this head" and
          count(far) == was, (says, count(far) - was))
    s = w.seats(cr.ref, "consume")[0]
    was, me, acc, says = count(s), w.w[1].owner, w.w[1].account, []
    for i in range(6):
        part = cr.part()
        at = part.index(bytes.fromhex(cr.bd) if isinstance(cr.bd, str) else cr.bd)
        part = part[:at] + H("made up", i) + part[at + 32:]
        c = op.read_credit(w.V, op.Cut(part + cr.rec), 0)
        binding, gh, rh, until = H("a binding", i), H("no head"), H("no reply"), w.lab.roster.current() + 1
        b = bytes([op.PEER, 1]) + bytes(me.verify_key) + binding + op.u4.pack(until) + rh + k + gh + me.sign(op.grant_msg(until, rh, k, op.grant_for(binding, gh))).signature + \
            me.sign(core.auth_msg(c["nul"], acc, binding)).signature + part + cr.rec
        says.append(why(lambda: w.net.seat(s).use(b, k)))
    check("six made-up credits, each with another name: refused for their receipt, and no row kept", set(says) == {"credit: receipt"} and count(s) == was, (set(says), count(s) - was))

def halves_kept():

    w = World()
    h = w.w[0].head
    sp, vp = w.seats(h, "sign"), w.seats(h, "accept")
    w.lab.set_behavior(sp[:8] + vp[:3], "rotten")
    uses = []
    for k, off in enumerate((sp[8:10] + vp[3:4], sp[10:] + vp[4:])):
        w.lab.set_behavior(off, "silent")
        runner, b, _, d = asks(w, 0, 1, (k + 1) * U)
        uses.append((d["body"], w.net.seat(runner).run(b)[2:]))
        w.lab.set_behavior(off, "honest")
        w.p[0]._put(pending=None)
        w.w[0]._hbuilt = {}
    v = w.net.seat(vp[3])
    bd = core.body_digest(uses[1][0])
    had = (v._kept("took", bd), bool(v._kept("receipt", bd)))
    runner, _, _, d = asks(w, 1, 0, 5000, w.credit(op.payee_packet(*uses[0]), 1))
    r = why(lambda: v.use(op.use_packet(d), w.key(runner)))
    named = sorted(([q[0] for q in op.read_note(w.V, *n)] for n in v.c.mem.notices()), key=len)
    check("a verifier that holds only the finished copy of the first still writes down both halves", had == (None, True) and "already spent" in (r or "") and
          named == [sorted(vp[:3]), sorted(sp[:8])], (had, r, named))
    big = b"\x86" + b"\0" * op.FRAME
    says = {q: why(lambda: w.net.call(vp[3], q, big, w.key(runner))) for q in w.net.DOORS}
    check("a message longer than any of this form is refused at every door, before it is read", set(says.values()) == {"too long for any door"} and
          why(lambda: op.Cut(big)) == "too long for any door", says)

def counts_whole():

    w = World()
    r, b, peer, d = asks(w, 0, 1)
    w.net.seat(r).run(b)
    mem = w.lab.net.checkers[r].mem
    rows = lambda: mem.db.execute("SELECT count(*) FROM claim").fetchone()[0]
    had = rows()
    ok = mem.claim_each([[b"k1", b"k2"], [b"k3"]]), mem.claim_each([[b"k1", b"k2"], [b"k3"]]), mem.claim_each([[b"k1", b"k2"], [b"k4"]])
    check("both of a ticket's counts are written, or neither", ok == (True, False, True) and rows() == had + 4, (ok, rows() - had))
    real = mem.db

    class Dies:
        def execute(self, q, *a):
            return real.execute(q, *a)

        def executemany(self, q, vals):
            real.execute(q, vals[0])
            raise RuntimeError("power")
    mem.db = Dies()
    try:
        mem.claim_each([[b"m1"], [b"m2"]])
    except RuntimeError:
        pass
    mem.db = real
    check("also when power fails between them", mem.lookup(b"m1") is None and mem.lookup(b"m2") is None and mem.claim_each([[b"m1"], [b"m2"]]))
    s = w.net.seat(next(q for q in w.seats(d["body"]["old_head"], "sign") if q != r))
    t, read, seen = op.passed_on(w.p[0].ticket(r)), op.read_body, []
    says = [why(lambda: s.give(t, w.key(r))) for _ in range(op.ANSWERS_AN_EPOCH)]
    op.read_body = lambda *a: seen.append(1) or read(*a)
    try:
        fifth = why(lambda: s.give(t, w.key(r)))
    finally:
        op.read_body = read
    check("after four fetches of one answer the fifth is refused before anything stored is read", says == [None] * 4 and fifth == op.NO and not seen, (says, fifth, len(seen)))

def today_meets_new():

    w = World(switch=False, payee_vouch=True)
    a, b = w.w
    cert = a.pay([{"payee": b.account, "amount": U}])
    ref = op.ref_of(cert.spent_head())
    s = w.lab.net.checkers[w.seats(ref, "accept")[0]]
    key = H("vhead", ref["account"], ref["index"])
    other = json.loads(core.canon(cert.body))
    other["fee"] += 1
    sp = w.seats(ref, "sign")
    s0 = sorted(cert.sigs)[0]
    new = bytes([6, 1]) + op.opening(other) + op.joined(sp, {s0: bls.sign(w.lab.net.checkers[s0].bsk, H("sign2", op.statement(other)))})
    s.mem.db.execute("DELETE FROM claim WHERE k=?", (key,))
    s.mem.claim(key, core.body_digest(other), lambda q: b"", new)
    r = why(lambda: s._claim_head(cert))
    check("today's form meets a row of the new form: refused in words, and the pair names the seat that signed both",
          r == "the payer's head is already spent by another body" and [[q[0] for q in op.read_note(w.V, *n)] for n in s.mem.notices()] == [[s0]], r)

def credit_twice(loose):
    w = World(loose=loose)
    pk, _ = w.pay(0, 1)
    c = w.credit(pk, 1)
    w.pay(1, 0, 5000, c)
    return why(lambda: w.pay(1, 0, 5000, c))

def credit_old(loose):
    w = World(loose=loose)
    pk, _ = w.pay(0, 1)
    c = w.credit(pk, 1)
    w.lab.tick(w.P.fold_window + 1)
    return why(lambda: w.pay(1, 0, 5000, c))

def credit_strangers(loose):
    w = World(loose=loose, accounts=3)
    pk, _ = w.pay(0, 1)
    c = w.credit(pk, 1)
    thief = w.p[2]
    v, r, nonce = hidden.unseal(w.w[1].owner._signing_key, w.w[1].account, c.out)
    w.w[2].opening_of = lambda cert, i: (v, r, nonce)
    return why(lambda: op.pay(w.net, thief, w.w[0].account, 5000, c))

def receipt_short(loose):

    w = World(loose=loose)
    runner, b, _, d = asks(w, 0, 1)
    rec = w.net.seat(runner).run(b)[2:]
    sp, k = w.seats(w.w[0].head, "sign"), w.P.n - 1
    part = op.joined(sp, {s: bls.sign(w.lab.net.checkers[s].bsk, H("sign2", d["st"])) for s in sp[:k]})
    c = op.Credit(w.V, op.payee_packet(d["body"], part + rec[96 + w.V.nb:]))
    c.claim = hidden.unseal(w.w[1].owner._signing_key, w.w[1].account, c.out)[2]
    return why(lambda: w.pay(1, 0, 5000, c))

def skip_lie(loose):

    w = World(loose=loose)
    _, _ = w.pay(0, 1)
    h = w.w[0].head
    runner, b, peer, d = asks(w, 0, 1)
    liar, later = w.seats(h, "sign")[:2]
    seat, c = w.net.seat(liar), w.lab.net.checkers[liar]
    other, outs = H("another body"), H("other outputs")
    ref = op.ref_of(h)
    o = op.ref_bytes(ref) + op.made(other, outs) + H("a head") + op.u4.pack(h["epoch"]) + b"\0"
    st = op.stmt(ref, op.made(other, outs), H("a head"), h["epoch"])
    mine = bytes([0]) + (7).to_bytes(8, "big") + c.sk.sign(op.own_msg(st, liar, 7)).signature
    seat.skip = lambda ask: o + other + outs + mine + b"\0" * 96
    got = why(lambda: w.net.seat(later).sign(peer, w.key(runner)))
    return None if got and "conflicting" in got else (got or "the payment is signed all the same")

def skip_true():

    w = World()
    h = w.w[0].head
    liar, later = w.seats(h, "sign")[:2]
    r1, b1, p1, d1 = asks(w, 0, 1)
    first = w.net.seat(liar).sign(p1, w.key(r1))
    w.p[0]._put(pending=None)
    w.w[0]._hbuilt = {}
    r2, b2, p2, d2 = asks(w, 0, 1, 2 * U)
    try:
        w.net.seat(later).sign(p2, w.key(r2))
        ev = None
    except Refused as e:
        ev = e.evidence
    role, ref, st, who = op.read_piece(w.V, ev[1])
    check("a true earlier signature is heard, by the one seat that gave it", who == {liar} and st == d1["st"])
    c = w.lab.net.checkers[liar]
    second = bytes([6, 3]) + op.opening(d2["body"]) + bytes([0]) + (9).to_bytes(8, "big") + \
        c.sk.sign(op.own_msg(d2["st"], liar, 9)).signature
    check("and burns it once it signs a second body", [q[0] for q in op.conflict(w.V, ev[1], second)] == [liar] and len(first) == 169)
    ask = w.lab.net.checkers[later]._skip_ask(h)
    stranger = w.lab.net.checkers[w.outsider(h)]
    check("a stranger who asks what a seat signed gets nothing", w.net.seat(liar).skip(stranger._skip_ask(h)(liar)) is None
          and w.net.seat(liar).skip(ask(liar)) is not None)
    mixed = dict(ask(liar), head=dict(h, epoch=h["epoch"] - 1))
    check("a question signed for one head gets nothing about another", w.net.seat(liar).skip(mixed) is None)
    check("today's question gets nothing about a head in the new form", w.lab.net.checkers[liar].query(h["account"], h["index"], ask(liar)) is None)
    size = len(w.net.seat(liar).skip(ask(liar)))
    check("a skip answer is 374 bytes", size == 374, size)

def abandon():
    w = World()
    h = w.w[0].head
    runner, b, peer, d = asks(w, 0, 1)
    s1, s2 = w.seats(h, "sign")[:2]
    owner = w.w[0].owner_sign(core.abandon_msg(core.rel_binding(w.P, {"body": d["body"]})))
    a = w.lab.net.checkers[s1].abandon(d["body"], owner)
    check("a seat that abandoned a payment never signs it", why(lambda: w.net.seat(s1).sign(peer, w.key(runner))))
    part = w.net.seat(s2).sign(peer, w.key(runner))
    check("a seat that signed a payment never abandons it", why(lambda: w.lab.net.checkers[s2].abandon(d["body"], owner)))
    gone = op.Today("abandoner", {"body": d["body"], "sigs": {s1: a["sig"]}})
    mine = bytes([6, 3]) + op.opening(d["body"]) + part[96:]
    check("signing and abandoning by two different seats names nobody", not op.conflict(w.V, mine, gone))
    c = w.lab.net.checkers[s1]
    lie = bytes([6, 1]) + op.opening(d["body"]) + op.joined(w.seats(h, "sign"), {s1: bls.sign(c.bsk, H("sign2", d["st"]))})
    check("one seat that does both, one of them in today's form, is named", [q[0] for q in op.conflict(w.V, lie, gone)] == [s1])

def change_over():
    w = World(switch=False)
    a, lab, V = w.w[0], w.lab, w.V
    check("before the change a head is refused in the new form", w.p[0].ready(a.last) and why(lambda: w.pay(0, 1)))
    lab.tick(FROM - 1)
    w.p[0]._put(pending=None)
    a._hbuilt = {}
    cert = a.pay([{"payee": w.w[1].account, "amount": U}])
    seat = w.net.seat(w.seats(cert.spent_head(), "sign")[0])
    other = json.loads(core.canon(cert.body))
    other["fee"] += 1
    check("no statement for a body the seat did not sign", why(lambda: seat.also(other)))
    q = op.Payer(w.net, a, ":memory:")
    check("a payment with no receipt yet is not ready", why(lambda: op.pay(w.net, q, w.w[1].account, U)))
    rec = w.p[0].ready(cert)
    lab.tick()
    c2 = a.pay([], [])
    w.p[0].ready(c2)
    check("a head from the change on is refused in today's form", why(lambda: a.pay([], [])))
    b = w.w[1]
    b2 = b.pay([], [])
    w.p[1].ready(b2)
    pk = op.payee_packet(cert.body, rec)
    check("a credit made in today's form is used in the new one", why(lambda: w.pay(1, 0, 5000, w.credit(pk, 1))) is None)

    ref, d = op.ref_of(cert.spent_head()), w.lab.net.checkers
    vp, sp = w.seats(ref, "accept"), w.seats(ref, "sign")
    for role, act, kind, pl in (("signer", "sign", 1, sp), ("verifier", "accept", 2, vp)):
        today, names = op.Today(role, cert), op.todays_piece(V, role, cert)[3]
        mk = lambda body, s: bytes([6, kind]) + op.opening(body) + op.joined(pl, {
            s: bls.sign(d[s].bsk, H(op.TAG[act], op.statement(body)))})
        s0 = sorted(names)[0]
        check(f"change-over, {role}: one body in both forms is no conflict", names and not op.conflict(V, today, mk(cert.body, s0)))
        two = core.Certificate(other, {}, [], owner=cert.owner)
        if role == "signer":
            two.sigs = {s0: {"serial": 5, "sig": d[s0]._sig(core.body_digest(other), 5).hex()}}
        else:
            two.accept = {s0: d[s0].sk.sign(core.accept_msg(core.body_digest(other))).signature.hex()}
        pairs = [(core.ser(cert), mk(other, s0)), (mk(other, s0), core.ser(cert)), (core.ser(cert), core.ser(two)), (core.ser(two), mk(cert.body, s0)),
                 (mk(cert.body, s0), mk(other, s0))]
        check(f"change-over, {role}: a kept notice names that seat in every mix of the two forms, either side first",
              [[x[0] for x in op.read_note(V, *q)] for q in pairs] == [[s0]] * 5 and not op.read_note(V, core.ser(cert), mk(cert.body, s0)))
        check(f"change-over, {role}: two bodies across the forms name the seat", [x[0] for x in op.conflict(V, today, mk(other, s0))] == [s0])

def burn_in_warm_up():
    w = World(switch=False)
    core.burn(w.lab.roster, [w.lab.checkers[0].seat], epoch=0)
    w.lab.tick(FROM - 1)
    now, R = w.lab.roster.current(), w.lab.roster
    h = {"epoch": now, "account": "", "index": 1}
    late = [e for e in range(now, now + 4) if core.new_form(w.P, R, dict(h, epoch=e))]
    check("epochs a burn makes do not shorten the warm-up", now >= FROM and not core.new_form(w.P, R, h) and late == [now + 1, now + 2, now + 3], (now, late))
    check("off by default", Params().onepass_from is None and not core.new_form(Params(), R, h))

def last_index():
    w = World()
    h = op.ref_of(w.w[0].head)
    cap = core.slot_cap(w.P)
    check("the last index an account may reach can't be spent", op.issued(w.V, h) and op.issued(w.V, dict(h, index=cap - 1)) and
          not op.issued(w.V, dict(h, index=cap)))

def second_runner():
    w = World()
    h = w.w[0].head
    r1, r2 = [s for s in sorted(w.lab.net.checkers) if s not in w.seats(h, "sign") + w.seats(h, "accept")][:2]
    seat, f = w.net.seat(r1), op.Runner._gather

    def dies(self, what, seats, need, chk, have=None):
        if what[0] == 3 and self is seat:
            raise Silent("the runner stops before round 3")
        return f(self, what, seats, need, chk, have)
    op.Runner._gather = dies
    try:
        pk, mix = w.pay(0, 1, runner=r1, then=(r2,))
    finally:
        op.Runner._gather = f
    check("a runner stops after round 2; another seat finishes from one ticket: 20 messages", pk and mix.count() == 20, mix.sent)

def lost_receipt():

    w = World()
    path = os.path.join(DIR, "wallet.db")
    p = op.Payer(w.net, w.w[0], path)
    p._put(state=w.p[0]._get("state"))
    p = op.Payer(w.net, w.w[0], path)
    h = w.w[0].head
    r1 = w.outsider(h)
    b = p.prepare(w.w[1].account, U, None, r1)
    w.net.seat(r1).run(b)
    calls = dict(w.net.calls)
    w.w[0].head, w.w[0]._hbuilt, w.w[0].bal_open = None, {}, None
    p = op.Payer(w.net, w.w[0], path)
    check("a wallet that lost its device's memory signs no second payment for the head", why(lambda: p.prepare(w.w[1].account, 2 * U, None, r1)))
    r2 = next(s for s in sorted(w.lab.net.checkers) if s != r1 and s not in w.seats(h, "sign"))
    reply = w.net.seat(r2).resume(p.ticket(r2))
    v = w.w[1].opening_of(w.credit(p.finish(reply), 1), 0)
    kept = p.unconfirmed()
    p.confirmed(kept[0][0])
    check("the payee's packet is kept until it is confirmed", len(kept) == 1 and not p.unconfirmed())
    check("the receipt is fetched, not made again", v[0] == U and w.net.calls["sign"] == calls["sign"] and w.w[0].balance() > 0)

def tickets():
    w = World()
    h = w.w[0].head
    r1 = w.outsider(h)
    b = w.p[0].prepare(w.w[1].account, U, None, r1)
    w.net.seat(r1).run(b)
    s = w.net.seat(w.seats(h, "accept")[0])
    r2, r3, r4 = [q for q in sorted(w.lab.net.checkers) if q != r1 and q not in w.seats(h, "sign") + w.seats(h, "accept")][:3]
    t2, t3 = (op.passed_on(w.p[0].ticket(r)) for r in (r2, r3))
    forged = op.passed_on(op.ticket(w.V, w.w[1].owner, w.p[0].pending()["body"], w.net.number(r2, h["epoch"]), 99, b"\0" * 32))
    none = w.net.seat(next(q for q in w.lab.net.checkers if q not in w.seats(h, "sign") + w.seats(h, "accept")))
    says = {why(lambda: s.give(t2, w.key(r4))), why(lambda: s.give(forged, w.key(r2))), why(lambda: none.give(t2, w.key(r2))),
            why(lambda: s.give(t2[:-1] + bytes([t2[-1] ^ 1]), w.key(r2)))}
    check("a stranger, a forged ticket and a seat with nothing stored all give one same refusal", says == {op.NO}, says)
    got = [why(lambda: s.give(t2, w.key(r2))) for _ in range(5)]
    check("a ticket is answered four times an epoch, then no more", got == [None] * 4 + [op.NO])
    check("and one runner can't use up another's share", why(lambda: s.give(t3, w.key(r3))) is None)

def stage_rows(loose):

    w = World(loose=loose)
    h = w.w[0].head
    r1 = w.outsider(h)
    w.net.seat(r1).run(w.p[0].prepare(w.w[1].account, U, None, r1))
    r2 = next(s for s in sorted(w.lab.net.checkers) if s != r1 and s not in w.seats(h, "sign"))
    body = w.p[0].pending()["body"]
    v = next(q for q in w.seats(h, "accept") if w.net.seat(q)._kept("accepted", core.body_digest(body)))
    got = []
    why(lambda: got.append(w.net.seat(v).give(op.passed_on(w.p[0].ticket(r2)), w.key(r2))[0]))
    return "the receipt is found" if got and got[0] else None

def served(places):

    return [x for x in places if not (isinstance(x, str) and x.startswith(core.UNSERVED))]

def silent_seats():
    w = World()
    h = w.w[0].head
    w.lab.set_behavior(served(w.seats(h, "sign")[:2] + w.seats(h, "accept")[:1]), "silent")
    _, mix = w.pay(0, 1, runner=w.outsider(h))
    check("two silent signers and one silent verifier cost the wallet no message", mix.count() == 19)
    w.lab.set_behavior(served(w.seats(w.w[1].head, "sign")[:3]), "silent")
    check("three silent signers of twelve stall it, and say so", "round 2" in (why(lambda: w.pay(1, 0, runner=w.outsider(w.w[1].head))) or ""))

class Post:

    def __init__(self):
        self.log, self.down, self.crash = [], False, False

    def __call__(self, no, goods, to):
        self.log.append(no)
        if self.crash:
            self.crash = False
            raise KeyboardInterrupt("the shop loses power")

    def sent(self, no):
        return None if self.down else no in self.log

def order_bound(loose):

    w = World(loose=loose)
    shop = op.Shop(w.V, w.w[1], ":memory:")
    mine = shop.issue(U, "a watch", "the thief's address")
    theirs = shop.issue(U, "a book", "the buyer's address")
    pk, _ = w.pay(0, 1, order=theirs)
    no, _, pays = shop.take(pk)
    return None if no == mine and pays else "the payment counts for the order it was made out to"

def shop():
    w = World(accounts=3)
    path = os.path.join(DIR, "shop.db")
    s, post = op.Shop(w.V, w.w[1], path), Post()
    no = s.issue(U, "a book", "home")
    pk, _ = w.pay(0, 1, order=no)
    ok = s.take(pk)[2] and s.deliver(no, post) == "done" and s.deliver(no, post) == "done"
    s = op.Shop(w.V, w.w[1], path)
    again = s.take(pk)
    check("one payment, one delivery; the packet sent again, after a restart, gets the same answer and buys nothing",
          ok and again == (no, U, False) and s.deliver(no, post) == "done" and len(post.log) == 1)
    pk2, _ = w.pay(2, 1, order=no)
    check("a second payment for a paid order is credited, not delivered", s.take(pk2)[1:] == (U, False) and s.deliver(no, post) == "done" and len(post.log) == 1)
    short = s.issue(2 * U, "a lamp", "home")
    pk3, _ = w.pay(0, 1, order=short)
    check("too little is credited and pays no order", s.take(pk3) == (short, U, False) and s.deliver(short, post) == "issued")
    pk4, _ = w.pay(0, 1, 5000)
    check("a payment with no order is credited and buys nothing", s.take(pk4) == (None, 5000, False))
    tag = op.Credit(w.V, pk).out["tag"]
    cr = op.Credit(w.V, pk)
    bare = hidden.h("order-claim", no, bytes.fromhex(cr.ref["account"]), cr.ref["index"].to_bytes(4, "big"), b"\0")
    zero = hidden.order_claim(no, b"\0" * 32, cr.ref["account"], cr.ref["index"], 0)
    check("nor by a claim number worked out without the blinding secret", cr.out["tag"] not in
          [hidden.payee_tag(w.w[1].account, q) for q in (bare, zero)] and hidden.payee_tag(w.w[1].account, cr.check(w.V, w.w[1])[2]) == cr.out["tag"])
    check("who knows the order number can't recognize the payment by its tag", hidden.payee_tag(w.w[1].account, no) != tag)

def crash(loose):

    w = World(loose=loose)
    path = os.path.join(DIR, f"crash{len(loose)}.db")
    s, post = op.Shop(w.V, w.w[1], path), Post()
    no = s.issue(U, "a book", "home")
    s.take(w.pay(0, 1, order=no)[0])
    post.crash = True
    try:
        s.deliver(no, post)
    except KeyboardInterrupt:
        pass
    s = op.Shop(w.V, w.w[1], path)
    if not loose:
        post.down = True
        assert s.deliver(no, post, True) == "a person decides" and len(post.log) == 1
        post.down = False
    s.deliver(no, post, True)
    return None if len(post.log) > 1 else f"sent {len(post.log)} time"

def evidence_doors():
    w = World()
    h = w.w[0].head
    s = w.seats(h, "sign")[0]
    ref = op.ref_of(h)
    made_up = [(("signer", ref, b"A", {s}), ("signer", ref, b"B", {s})), (("signer", ref, b"A", {s}), ("abandoner", ref, b"A", {s}))]
    check("evidence handed over already decoded names nobody", all(why(lambda: op.conflict(w.V, *q)) for q in made_up))
    check("only the seven doors can be reached from another seat", all(why(lambda: w.net.call(s, q)) == "no such door"
                                                                     for q in ("_share", "also", "run", "resume", "_keep", "skip")))

def use_evidence():

    w = World()
    pk, _ = w.pay(0, 1)
    cr = w.credit(pk, 1)
    _, _, _, d = asks(w, 1, 0, 5000, cr)
    acc, c = w.w[1].account, d["credit"]
    for act, pl in (("consume", w.seats(c["ref"], "consume")), ("approve", w.seats(c["ref"], "approve"))):
        part = lambda who, binding: op.use_piece(act, c, acc, binding, op.joined(pl, {
            s: bls.sign(w.lab.net.checkers[s].bsk, H(op.TAG[act], op.use_msg(c["nul"], acc, binding))) for s in who}))
        a, b = part(pl[:3], d["binding"]), part(pl[2:4], H("another payment"))
        check(f"two uses of one credit, {act}: the seat in both is named, and no other", [q[0] for q in op.conflict(w.V, a, b)] == [pl[2]])
        check(f"one use of one credit, {act}, is no conflict", not op.conflict(w.V, a, part(pl[2:4], d["binding"])))
        check(f"{act}: a map that names a seat that did not answer names nobody", not op.conflict(w.V, a, b[:-len(b[96 + 2 + 168:])] + a[96 + 2 + 168:]))

def bad_proof():
    w = World()
    w.V.rules_by_epoch = True
    h, r = w.w[0].head, w.outsider(w.w[0].head)
    _, b, peer, d = asks(w, 0, 1, runner=r)
    at = peer.index(bytes.fromhex(d["body"]["zk"]["rp"]))
    lie = peer[:at + 60] + bytes([peer[at + 60] ^ 1]) + peer[at + 61:]
    sp = w.seats(h, "sign")
    piece = lambda q: b"\6\7" + q + op.joined(sp, {s: bls.sign(w.lab.net.checkers[s].bsk, H("sign2", op.statement(op.read_body(w.V, q)))) for s in sp[:2]})
    check("seats that signed a false proof are named", {q[0] for q in op.false_proof(w.V, piece(lie))} == set(sp[:2]))
    check("seats that signed a true one are not", op.false_proof(w.V, piece(peer)) == [])
    w.V.rules_by_epoch = False
    check("while the rules of past epochs are not kept, a false proof names nobody", op.false_proof(w.V, piece(lie)) == [])

def lost_messages():

    for n, (lost, want) in enumerate((("request", 14 + 1 + 1 + 14 + 1 + 4), ("receipt", 14 + 1 + 1 + 1 + 4))):
        w = World(honest_wallets=True)
        r1, r2 = [s for s in sorted(w.lab.net.checkers) if s not in w.seats(w.w[0].head, "sign") + w.seats(w.w[0].head, "accept")][:2]
        mix, first = op.Mix(1), [True]
        send = mix.send

        def lossy(what, b, pad=0):
            got = send(what, b, pad)
            if what == lost and first[0]:
                first[0] = False
                return None
            return got
        mix.send = lossy
        pk, _ = w.pay(0, 1, runner=r1, then=(r2,), mix=mix)
        check(f"the {lost} is lost in the mix: the same payment goes through with {want} messages", pk and w.credit(pk, 1) and mix.count() == want, mix.sent)
    w = World(honest_wallets=True)
    mix, send = op.Mix(1), None
    send = mix.send
    mix.send = lambda what, b, pad=0: (send(what, b, pad), None)[1] if what == "to payee" else send(what, b, pad)
    pk, _ = w.pay(0, 1, mix=mix)
    kept = w.p[0].unconfirmed()
    check("the payee's packet is lost: it is kept, and good when sent again", pk is None and w.credit(bytes.fromhex(kept[0][1]["pk"]), 1))

def stops(step):

    w = World(honest_wallets=True)
    pk, _ = w.pay(0, 1)
    cr, h = w.credit(pk, 1), w.w[1].head
    out = [s for s in sorted(w.lab.net.checkers) if all(s not in w.seats(q, a) for q in (h, cr.ref) for a in ("sign", "accept"))]
    r1, r2 = out[:2]
    seat, f, ask = w.net.seat(r1), op.Runner._gather, w.net.ask

    def dies(self, what, seats, need, chk, have=None):
        if self is not seat or what[0] < step[0]:
            return f(self, what, seats, need, chk, have)
        if step[1] == "before":
            raise Silent("stopped")
        if step[1] == "partly":
            f(self, what, seats[:step[2]], step[2], chk)
            raise Silent("stopped")
        f(self, what, seats, need, chk)
        raise Silent("stopped")
    op.Runner._gather = dies
    try:
        assert why(lambda: w.pay(1, 0, 5000, cr, runner=r1))
    finally:
        op.Runner._gather = f
    late = step[0] == 3 or step[1] == "after" and step[0] == 2
    if late:
        w.lab.tick(w.P.epoch_grace + 1)
    n = dict(w.net.calls)
    p, got = w.p[1], None
    e1 = why(lambda: w.net.seat(r2).resume(p.ticket(r2)))
    if e1 is None:
        got = p.finish(w.net.seat(r2).resume(p.ticket(r2)))
    else:
        got = p.finish(w.net.seat(r2).run(p.resend(r2)))
    again = w.net.calls.get("sign", 0) - n.get("sign", 0)
    return got is not None and w.w[0].opening_of(op.Credit(w.V, got), 0)[0] == 5000, "whole request again" if e1 else "one ticket", late, again

def takeovers():
    for step in ((1, "before"), (1, "partly", 3), (2, "before"), (2, "partly", 1), (2, "after"), (3, "before"), (3, "partly", 1), (3, "after")):
        ok, how, late, again = stops(step)
        check(f"the runner stops {step[1]} round {step[0]}" + (f", {step[2]} seats in" if len(step) > 2 else "") +
              (", and the signing dates pass" if late else ""), ok and (not late or again == 0), f"{how}; {again} new signings asked")

def bad_giver():

    w = World()
    pk, _ = w.pay(0, 1)
    cr, h = w.credit(pk, 1), w.w[1].head
    out = [s for s in sorted(w.lab.net.checkers) if all(s not in w.seats(q, a) for q in (h, cr.ref) for a in ("sign", "accept"))]
    seat, f = w.net.seat(out[0]), op.Runner._gather

    def dies(self, what, *a):
        if self is seat and what[0] == 3:
            f(self, what, a[0][:2], 2, a[2])
            raise Silent("stopped")
        return f(self, what, *a)
    op.Runner._gather = dies
    try:
        why(lambda: w.pay(1, 0, 5000, cr, runner=out[0]))
    finally:
        op.Runner._gather = f
    for s in (w.seats(h, "accept")[0], w.seats(h, "sign")[0]):
        g, true = w.net.seat(s), w.net.seat(s).give
        spoil = lambda b: b[:-300] + bytes([b[-300] ^ 1]) + b[-299:] if len(b) > 400 else b
        g.give = lambda t, link, true=true: tuple(spoil(q) for q in true(t, link))
    check("spoiled answers from two seats don't stop a takeover", why(lambda: w.net.seat(out[1]).resume(w.p[1].ticket(out[1]))) is None)

def copy_only():
    w = World()
    h = w.w[0].head
    r1 = w.outsider(h)
    w.net.seat(r1).run(w.p[0].prepare(w.w[1].account, U, None, r1))
    last = next(s for s in w.seats(h, "accept") if w.net.seat(s)._kept("accepted", core.body_digest(w.p[0].pending()["body"])) is None)
    r2 = next(s for s in sorted(w.lab.net.checkers) if s != r1 and s not in w.seats(h, "sign"))
    got = w.net.seat(last).give(op.passed_on(w.p[0].ticket(r2)), w.key(r2))
    check("a seat that has only the finished receipt's copy can give it", got[0] and not any(got[1:]))

def two_devices():
    import threading
    w = World()
    path = os.path.join(DIR, "two.db")
    st = w.p[0]._get("state")
    op.Payer(w.net, w.w[0], path)._put(state=st)
    wallets = []
    for _ in range(2):
        q = core.Wallet(w.P, w.lab.roster, w.lab.net, "a")
        q.owner, q.account = w.w[0].owner, w.w[0].account
        wallets.append(q)
    out, gate = [], threading.Barrier(2)

    def device(i):
        p = op.Payer(w.net, wallets[i], path)
        gate.wait()
        out.append(why(lambda: p.prepare(w.w[1].account, (i + 1) * 1000, None, w.outsider(wallets[i].head))))
    ts = [threading.Thread(target=device, args=(i,)) for i in range(2)]
    [t.start() for t in ts], [t.join() for t in ts]
    check("two devices of one wallet, at once: one signs, the other is refused", sorted(x is None for x in out) == [False, True], out)
    spath = os.path.join(DIR, "shop2.db")
    s1, post = op.Shop(w.V, w.w[1], spath), Post()
    no = s1.issue(U, "a book", "home")
    s1.take(w.pay(0, 1, order=no)[0])
    s2 = op.Shop(w.V, w.w[1], spath)

    class Slow(Post):
        def __call__(self, no, goods, to):
            self.seen = s2.deliver(no, post)
            post(no, goods, to)
    slow = Slow()
    check("two devices of one shop, at once: the goods go out once", s1.deliver(no, slow) == "done" and slow.seen == "sending" and len(post.log) == 1)

def slow_device():

    w = World()
    path = os.path.join(DIR, "slow.db")
    op.Payer(w.net, w.w[0], path)._put(state=w.p[0]._get("state"))
    q = core.Wallet(w.P, w.lab.roster, w.lab.net, "a")
    q.owner, q.account = w.w[0].owner, w.w[0].account
    a, b = op.Payer(w.net, w.w[0], path), op.Payer(w.net, q, path)
    r = w.outsider(w.w[0].head)
    reply = w.net.seat(r).run(a.prepare(w.w[1].account, 1000, None, r))
    inner, done = op.receipt_ok, []

    def slow(*k):
        op.receipt_ok = inner
        a.db.execute("pragma busy_timeout=100")
        try:
            a.finish(reply)
            a.prepare(w.w[1].account, 2000, None, w.outsider(a.w.head))
            done.append("a went on")
        except Exception as e:
            done.append(type(e).__name__)
        return inner(*k)
    op.receipt_ok = slow
    got = why(lambda: b.finish(reply))
    op.receipt_ok = inner
    check("a slow device holds the lock while it checks: nobody writes in between", got is None and done == ["OperationalError"], done)
    a.prepare(w.w[1].account, 2000, None, w.outsider(b.w.head))
    second = a.pending()
    check("the same receipt again touches neither the next payment nor its secrets", why(lambda: b.finish(reply)) and a.pending() == second and
          a.w.head == second["body"]["old_head"])
    check("a device with an old head signs for the new one", a.w.balance() == b.w.balance())

def carried_on():

    w = World(honest_wallets=True)
    path = os.path.join(DIR, "on.db")
    op.Payer(w.net, w.w[0], path)._put(state=w.p[0]._get("state"))
    p, h = op.Payer(w.net, w.w[0], path), w.w[0].head
    r1, r2, r3 = [s for s in sorted(w.lab.net.checkers) if s not in w.seats(h, "sign") + w.seats(h, "accept")][:3]
    w.lab.set_behavior([r1, r2], "silent")
    bad = why(lambda: op.pay(w.net, p, w.w[1].account, U, None, r1, then=(r2,)))
    bd = core.body_digest(p.pending()["body"])
    p = op.Payer(w.net, w.w[0], path)
    pk, mix = op.carry_on(w.net, p, (r3,), again=True)
    check("a payment that every seat tried has failed is carried on later, the same one", bad and op.Credit(w.V, pk).bd == bd, mix.sent)

def crash_before_claim():

    w = World()
    h, r = w.w[0].head, w.outsider(w.w[0].head)
    _, b, peer, d = asks(w, 0, 1, runner=r)
    s = w.seats(h, "sign")[0]
    c = w.lab.net.checkers[s]
    inner = c._reserve_and_claim

    def power_fails(*a, **k):
        inner(*a, **k)
        raise Silent("power fails")
    c._reserve_and_claim = power_fails
    lost = why(lambda: w.net.seat(s).sign(peer, w.key(r)))
    c._reserve_and_claim = inner
    r2 = next(q for q in sorted(w.lab.net.checkers) if q != r and q not in w.seats(h, "sign"))
    got = w.net.seat(s).give(op.passed_on(w.p[0].ticket(r2)), w.key(r2))
    check("a signer whose power fails just after its claim still gives what it signed", lost and got[1] == peer and len(got[3]) == 169)
    v = w.seats(h, "accept")[0]
    sp = w.seats(h, "sign")[:w.P.n]
    a = {q: w.net.seat(q).sign(peer, w.key(r)) for q in sp}
    pack = op.u4.pack(len(peer)) + peer + op.joined(w.seats(h, "sign"), {q: z[:96] for q, z in a.items()}) + b"".join(a[q][96:] for q in sp)
    cv = w.lab.net.checkers[v]
    claim = cv.mem.claim

    def stops(key, *k, **kw):
        if k[0] == d["bd"]:
            raise Silent("power fails before the claim")
        return claim(key, *k, **kw)
    looked = w.net.seat(v)._admit
    w.net.seat(v)._admit = lambda *k: None
    cv.mem.claim = stops
    lost = why(lambda: w.net.seat(v).accept(pack, w.key(r)))
    cv.mem.claim, w.net.seat(v)._admit = claim, looked
    got = w.net.seat(v).give(op.passed_on(w.p[0].ticket(r2)), w.key(r2))
    check("a verifier whose power fails just before its claim does not pass as having accepted", lost and got[2] == pack and got[3] == b"")

def lying_copy():
    w = World()
    h, r = w.w[0].head, w.outsider(w.w[0].head)
    b = w.p[0].prepare(w.w[1].account, U, None, r)
    d = op.read_request(w.V, op.peer_form(b), w.key(r), "sign")
    rec = w.net.seat(r).run(b)[2:]
    good, v = op.copy_packet(d, rec), w.net.seat(w.seats(h, "accept")[0])
    at = 2 + 141 + 64
    flip = lambda i: good[:i] + bytes([good[i] ^ 1]) + good[i + 1:]
    check("a copy with another binding, another salt, or from another seat is not kept", all(why(q) for q in (
        lambda: v.copy(flip(at), w.key(r)), lambda: v.copy(flip(at + 32), w.key(r)),
        lambda: v.copy(good, v.key()))) and why(lambda: v.copy(good, w.key(r))) is None, f"{len(good)} bytes with these small quorums")

def role_games():

    class Any(str):
        def __eq__(self, o):
            return True
        __hash__ = str.__hash__
    w = World(switch=False)
    c = w.w[0].pay([], [])
    check("a role that is not a plain word is refused", why(lambda: op.conflict(w.V, op.Today(Any("signer"), c), op.Today("signer", c))))

def old_rates():

    w = World()
    w.V.rules_by_epoch = True
    h, r = w.w[0].head, w.outsider(w.w[0].head)
    _, _, peer, d = asks(w, 0, 1, runner=r)
    sp = w.seats(h, "sign")
    ev = b"\6\7" + peer + op.joined(sp, {s: bls.sign(w.lab.net.checkers[s].bsk, H("sign2", d["st"])) for s in sp[:2]})
    rates, fee, says = w.lab.roster.epoch_rates, core.fee_for, []
    w.lab.roster.epoch_rates = [{} for _ in rates]
    says.append(op.false_proof(w.V, ev))
    w.lab.roster.epoch_rates = rates
    core.fee_for = lambda *a: fee(*a) + 1
    says.append(op.false_proof(w.V, ev))
    core.fee_for = fee
    check("a true proof judged under other rates or fees names nobody", says == [[], []], says)

def lock_out(loose):

    w = World(loose=loose, accounts=3)
    pk, _ = w.pay(0, 1)
    cr, thief = w.credit(pk, 1), w.w[2].owner
    acc, vk, key = w.w[2].account, bytes(thief.verify_key), w.key(w.outsider(cr.ref))
    for k in range(op.BODIES):
        binding, gh, rh, until = H("a binding", k), H("no head"), H("no reply"), w.lab.roster.current() + 1
        b = bytes([op.PEER, 1]) + vk + binding + op.u4.pack(until) + rh + key + gh + \
            thief.sign(op.grant_msg(until, rh, key, op.grant_for(binding, gh))).signature + thief.sign(core.auth_msg(cr.nul, acc, binding)).signature + \
            cr.part() + cr.rec
        for a in ("consume", "approve"):
            for s in w.seats(cr.ref, a):
                assert why(lambda: w.net.seat(s).use(b, key))
    e = why(lambda: w.pay(1, 0, 5000, cr))
    return None if e and "too many" in e else "the true owner still uses it"

def too_many(loose):

    w = World(loose=loose)
    h = w.w[0].head
    r, s = w.outsider(h), w.seats(h, "sign")[0]
    says = []
    for k in range(op.BODIES + 1):
        _, _, peer, _ = asks(w, 0, 1, 1000 + k, None, r)
        says.append(why(lambda: w.net.seat(s).sign(peer, w.key(r))) or "")
        w.p[0]._put(pending=None)
        w.w[0]._hbuilt = {}
    return says[-1] if "too many" in says[-1] else None

def again_and_again(loose):

    w = World(loose=loose)
    h = w.w[0].head
    r, r2 = two_outsiders(w, h)
    _, _, peer, d = asks(w, 0, 1, 1000, None, r)
    s = w.net.seat(w.seats(h, "sign")[0])
    says = [why(lambda: s.sign(peer, w.key(r))) for _ in range(op.LOOKS + 1)]
    assert not any(says[:-1]), says
    if says[-1]:
        b2 = op.peer_form(w.p[0].resend(r2))
        check("another runner the owner turns to is still served, with the same answer", s.sign(b2, w.key(r2)) == w.lab.net.checkers[s.c.seat].mem.lookup(
            H("claim", h["account"], h["index"]))[2])
        check("and the payment goes through with it", why(lambda: op.carry_on(w.net, w.p[0], [r2], again=True)) is None)
    return says[-1]

def many_runners(loose):

    w, most = World(loose=loose), op.ALL_LOOKS
    h = w.w[0].head
    asks(w, 0, 1, 1000, None, w.outsider(h))
    used = set(w.seats(h, "sign") + w.seats(h, "accept"))
    rs, s = [q for q in sorted(w.lab.net.checkers) if q not in used][:4], w.net.seat(w.seats(h, "sign")[0])
    op.ALL_LOOKS = 3 * op.LOOKS
    try:
        says = [[why(lambda: s.sign(b, w.key(q))) for _ in range(op.LOOKS)] for q in rs for b in [op.peer_form(w.p[0].resend(q))]]
    finally:
        op.ALL_LOOKS = most
    assert not any(sum(says[:3], [])), says
    return says[3][0]

def bad_receipts(loose):

    w, most, real, n = World(loose=loose), op.BAD_RECEIPTS, op.receipt_ok, []
    cr = w.credit(w.pay(0, 1)[0], 1)
    h = w.w[1].head
    r, r2 = [q for q in sorted(w.lab.net.checkers) if q not in {s for q in (h, cr.ref) for a in ("sign", "accept") for s in w.seats(q, a)}][:2]
    _, b, _, d = asks(w, 1, 0, 5000, cr, r)
    use, s = op.use_packet(d), w.net.seat(w.seats(cr.ref, "consume")[0])
    bad = use[:-w.V.rec + 9] + bytes([use[-w.V.rec + 9] ^ 1]) + use[-w.V.rec + 10:]
    op.BAD_RECEIPTS, op.receipt_ok = 4, lambda *a: n.append(1) or real(*a)
    try:
        says = [why(lambda: s.use(bad, w.key(r))) for _ in range(5)]
        if says[4] == "too many bad receipts from this runner":
            check("the fifth bad receipt is not looked at", len(n) == 4 and "too many" not in "".join(map(str, says[:4])), (len(n), says))
            check("nor is a good one from the same runner; another runner is served", why(lambda: s.use(use, w.key(r))) == says[4] and
                  why(lambda: s.use(op.use_packet(op.read_request(w.V, w.p[1].resend(r2), w.key(r2), "runner")), w.key(r2))) is None)
    finally:
        op.BAD_RECEIPTS, op.receipt_ok = most, real
    return says[4] if "too many" in str(says[4]) else None

def looks_at_use():

    w, real, n = World(), op.receipt_ok, []
    cr = w.credit(w.pay(0, 1)[0], 1)
    r, _, _, d = asks(w, 1, 0, 5000, cr, w.outsider(w.w[1].head, cr.ref))
    s, use = w.net.seat(w.seats(cr.ref, "approve")[0]), op.use_packet(d)
    op.receipt_ok = lambda *a: n.append(1) or real(*a)
    try:
        says = [why(lambda: s.use(use, w.key(r))) for _ in range(op.LOOKS + 3)]
    finally:
        op.receipt_ok = real
    check("a use asked again and again: the receipt is checked 8 times and no more", len(n) == op.LOOKS and not any(says[:op.LOOKS]) and
          set(says[op.LOOKS:]) == {"the same request too often in this epoch"}, (len(n), says[op.LOOKS:]))

def copies_again(loose):

    w, real, n, seen = World(loose=loose), op.receipt_ok, [], []
    call = w.net.call
    w.net.call = lambda s, what, *a: (seen.append((s, a)) if what == "copy" else None, call(s, what, *a))[1]
    w.pay(0, 1)
    op.receipt_ok = lambda *a: n.append(1) or real(*a)
    try:
        says = [why(lambda: w.net.seat(seen[0][0]).copy(*seen[0][1])) for _ in range(3)]
    finally:
        op.receipt_ok = real
    return None if n else f"not checked again: {says}"

def strange_runner(loose):

    w = World(loose=loose)
    cr = w.credit(w.pay(0, 1)[0], 1)
    _, _, _, d = asks(w, 1, 0, 5000, cr)
    key, until = H("no seat at all"), d["grant"][4:8]
    g = d["grant"][:8] + w.w[1].owner.sign(op.grant_msg(op.u4.unpack(until)[0], d["at"], key, op.grant_for(d["binding"], d["gh"]))).signature
    return why(lambda: w.net.seat(w.seats(cr.ref, "consume")[0]).use(op.use_packet(dict(d, key=key, grant=g)), key))

def old_store():

    import sqlite3
    w, f, g = World(switch=False), os.path.join(DIR, "old_store.db"), os.path.join(DIR, "new_store.db")
    db = sqlite3.connect(f)
    db.execute("create table state(k text primary key, v text)")
    db.execute("insert into state values('state','{}')")
    db.commit()
    db.close()
    e = why(lambda: op.Payer(w.net, w.w[0], f))
    check("a store of an older version is refused before anything is read from it", "version 1" in str(e), e)
    check("an empty store is taken, and taken again", why(lambda: op.Payer(w.net, w.w[0], g)) is None and why(lambda: op.Payer(w.net, w.w[0], g)) is None)

def two_outsiders(w, h):
    used = set(w.seats(h, "sign") + w.seats(h, "accept"))
    return [s for s in sorted(w.lab.net.checkers) if s not in used][:2]

def short_rounds(guard):

    def attack(loose):
        w = World(loose=loose)
        pk, _ = w.pay(0, 1)
        r, b, peer, d = asks(w, 1, 0, 5000, w.credit(pk, 1))
        h, k = d["body"]["old_head"], w.key(r)
        use, um, r1 = op.use_packet(d), op.use_msg(d["credit"]["nul"], h["account"], d["binding"]), b""
        for act, q in (("consume", w.P.n), ("approve", w.P.u)):
            pl = w.seats(d["credit"]["ref"], act)
            r1 += op.joined(pl, {s: w.net.seat(s).use(use, k) for s in pl[:q]})
        sp = w.seats(h, "sign")
        if guard == "round1_answers":
            return why(lambda: w.net.seat(sp[0]).sign(peer + r1[:40] + bytes([r1[40] ^ 1]) + r1[41:], k))
        if guard == "predecessor":
            at = len(b) - 72 - 128 - w.V.rec
            fake = op.peer_form(b[:at] + bytes([b[at] ^ 1]) + b[at + 1:])
            return why(lambda: w.net.seat(sp[0]).sign(fake + r1, k))
        some = w.P.n - (guard == "n_signers")
        got = {s: w.net.seat(s).sign(peer + r1, k) for s in sp[:some]}
        owns = [got[s][96:] for s in sp[:some]]
        if guard == "own_statements":
            owns[0] = owns[1]
        pack = op.u4.pack(len(peer + r1)) + peer + r1 + op.joined(sp, {s: a[:96] for s, a in got.items()}) + b"".join(owns)
        return why(lambda: w.net.seat(w.seats(h, "accept")[0]).accept(pack, k))
    return attack

def wallet_checks():
    w = World(honest_wallets=True, accounts=2)
    pk, _ = w.pay(0, 1)
    c = w.credit(pk, 1)
    w.lab.tick(w.P.fold_window + 1)
    check("what a runner would refuse is refused by the wallet first, and leaves it free to pay", why(lambda: w.pay(1, 0, 5000, c)) and
          w.p[1].pending() is None and why(lambda: w.pay(1, 0, 5000)) is None)

def signed_by(w, i, bd):
    h = w.w[i].head
    rows = [w.lab.net.checkers[s].mem.lookup(H("claim", h["account"], h["index"])) for s in w.seats(h, "sign")]
    return sum(q is not None and q[0] == bd for q in rows)

def stuck(w, cr, how_many, amount=5000, first=0):

    h = w.w[1].head
    r, b, peer, d = asks(w, 1, 0, amount, cr)
    use, um, r1, k = op.use_packet(d), op.use_of(d), b"", w.key(r)
    for act, q in (("consume", w.P.n), ("approve", w.P.u)):
        pl = w.seats(cr.ref, act)
        r1 += op.joined(pl, {s: w.net.seat(s).use(use, k) for s in pl[:q]})
    for s in w.seats(h, "sign")[first:first + how_many]:
        w.net.seat(s).sign(peer + r1, k)
    return r, d

def look_first(loose):

    w = World(loose=loose, watch=True)
    h = w.w[0].head
    w.lab.set_behavior(w.seats(h, "sign")[:3], "silent")
    e = why(lambda: w.pay(0, 1, runner=w.outsider(h)))
    n = signed_by(w, 0, core.body_digest(w.p[0].pending()["body"]))
    w.lab.set_behavior(w.seats(h, "sign")[:3], "honest")
    r = w.outsider(h)
    g = why(lambda: op.give_up(w.net, w.p[0], r, now=True))
    return None if g and n == 9 else f"{n} signed; {e}; given up: {g is None}"

def given_up():

    w = World(watch=True, honest_wallets=True, accounts=3)
    start = sum(a.bal_open.v + a.fc_open.v for a in w.w)
    pk, _ = w.pay(0, 1)
    cr = w.credit(pk, 1)
    r, d = stuck(w, cr, 2)
    check("a payment that can still be signed is not given up by accident", why(lambda: op.give_up(w.net, w.p[1], r)) == "this payment can still be signed")
    w.lab.tick(w.P.epoch_grace + 1)
    check("once its dates have passed it can't be signed any more", "not begun: 2 of the 10" in (why(lambda: w.net.seat(r).resume(w.p[1].ticket(r))) or ""))
    back, mix = op.give_up(w.net, w.p[1], r)
    check("a payment signed by two of twelve is given up; its credit comes back", back == pk and w.p[1].pending() is None, mix.sent)
    again = w.credit(back, 1)
    check("the next payment must use that credit", "or it is lost" in (why(lambda: w.pay(1, 0, 5000)) or ""))
    pk2, mix = w.pay(1, 2, 7000, again)
    c2 = w.credit(pk2, 2)
    fees = 2 * core.fee_for(w.P, [{"payee": w.w[2].account, "amount": 7000}], w.w[1].rate())
    held = sum(a.bal_open.v + a.fc_open.v for a in w.w) + 7000
    check("and goes through, from the same head, with every seat guarded; value is conserved", held + fees == start and w.p[1]._get("state")["dead"] == [], (held, fees, start, mix.sent))
    check("the payee can spend it", why(lambda: w.pay(2, 0, 3000, c2)) is None)
    use = op.use_packet(d)
    late = [why(lambda: w.net.seat(s).use(use, w.key(r))) for s in w.seats(cr.ref, "consume")]
    check("the credit can't go back to the payment given up: every seat that let it go refuses", sum(q is not None for q in late) >= w.P.n, late[0])
    check("today's readers of a seat's store still read it", all(type(w.lab.net.checkers[s].defenses(cr.nul)) is list for s in w.seats(cr.ref, "consume")))

def given_up_often():
    w = World(watch=True, honest_wallets=True)
    pk, _ = w.pay(0, 1)
    cr = w.credit(pk, 1)
    for k in range(2):
        stuck(w, cr, 1, 5000 + k, k)
        cr = w.credit(op.give_up(w.net, w.p[1], w.outsider(w.w[1].head), now=True)[0], 1)
    dead = w.p[1]._get("state")["dead"]
    pk, mix = w.pay(1, 0, 6000, cr)
    check("two payments of one head given up one after the other; the third goes through", len(dead) == 2 and w.credit(pk, 0), mix.sent)

def payee_held_up(loose):

    w, r, c2, free = after_give_up(2, loose)
    w.lab.set_behavior(free[:1], "silent")
    e = why(lambda: w.pay(2, 0, 3000, c2, runner=r))
    return None if "round 1" in (e or "") and "9 of the 10" in e else f"the credit is used: {e is None}"

def after_give_up(k, loose=()):

    w = World(watch=True, honest_wallets=True, accounts=3, loose=loose)
    h, h2, q = w.w[1].head, w.w[2].head, sorted(w.lab.net.checkers)
    w.place(h, q[:17])
    w.place(h2, q[17:34])
    free = w.seats(h, "sign")[k:]
    cr = w.credit(w.pay(0, 1)[0], 1)
    if k is not None:
        stuck(w, cr, k)
        cr = w.credit(op.give_up(w.net, w.p[1], w.outsider(w.w[1].head), now=True)[0], 1)
    return w, w.outsider(h, h2), w.credit(w.pay(1, 2, 7000, cr)[0], 2), free

def payee_not_held_up():

    for k in (None, 0, 2):
        w, r, c2, free = after_give_up(k)
        w.lab.set_behavior(free[:3], "silent")
        three = why(lambda: w.pay(2, 0, 3000, c2, runner=r))
        w.lab.set_behavior(free[2:3], "honest")
        two = why(lambda: op.carry_on(w.net, w.p[2], [r], again=True))
        kept = sum(w.lab.net.checkers[s].mem.lookup(H("kept", "source", c2.bd)) is not None for s in w.seats(c2.ref, "consume"))
        told = [op.read_note(w.V, *q) for s in w.seats(c2.ref, "consume") for q in w.lab.net.checkers[s].mem.notices()]
        check(f"each of them has a notice to send, and it names nobody: {len(told)}", told == [[]] * k, told)
        check(f"a payee's credit works with two seats of twelve down, not three; payment given up before it: {'none' if k is None else f'{k} signers'}",
              "9 of the 10" in (three or "") and two is None and kept == k, (three, two, kept))

def path_added(loose):

    w = World(loose={*loose, "free_body"}, watch=True, honest_wallets=True)
    cr = w.credit(w.pay(0, 1)[0], 1)
    r = w.outsider(w.w[1].head)
    w.p[1].prepare(w.w[0].account, 4000, None, r)
    one = op.spend_bytes(w.p[1].pending()["body"])
    op.give_up(w.net, w.p[1], r, now=True)
    b = w.p[1].prepare(w.w[0].account, 5000, cr, r)
    try:
        d = op.read_request(w.V, b, w.key(r), "runner")
        assert len(d["dead"]) == 1 and not d["path"]
        d["path"] = [dict(g, spend=one) for g in d["dead"]]
        for s in w.seats(cr.ref, "consume") + w.seats(cr.ref, "approve"):
            w.net.seat(s).use(op.use_packet(d), w.key(r))
    except ERR as e:
        good = why(lambda: op.carry_on(w.net, w.p[1], [r]))
        assert good is None, good
        return f"{getattr(e, 'why', '') or type(e).__name__}; the owner's own request goes through: {good is None}"
    return None if why(lambda: op.carry_on(w.net, w.p[1], [r])) else "the owner's own request goes through"

def all_overlap():

    w = World()
    h = w.w[0].head
    pl = w.seats(h, "sign")
    rn = w.net.seat(w.outsider(h))
    ask, w.net.ask = w.net.ask, lambda what, seats, *a: [(s, b"\0", None) for s in seats]
    try:
        e = why(lambda: rn._look([(1, pl, w.P.n)], (), b""))
        e2 = why(lambda: rn._look([(2, pl, 0), (1, pl, w.P.n)], (), b"x"))
    finally:
        w.net.ask = ask
    check("a seat that is busy for one head still counts for the credit, when one set of seats serves both", e is None and e2 is None, (e, e2))

def older_handoff():

    w = World(switch=False, honest_wallets=True)
    w.lab.tick(FROM - 1)
    p, a = w.p[0], w.w[0]
    first = old_pay(w, 0)
    behind = dict(head=a.head, bal=a.bal_open, fc=a.fc_open)
    second = old_pay(w, 0)
    warm, w.net.warm = w.net.warm, lambda cert: (_ for _ in ()).throw(KeyboardInterrupt())
    try:
        p.ready(second)
    except KeyboardInterrupt:
        pass
    w.net.warm = warm
    ahead = {k: getattr(a, {"head": "head", "bal": "bal_open", "fc": "fc_open"}[k]) for k in behind}
    a.head, a.bal_open, a.fc_open = behind["head"], behind["bal"], behind["fc"]
    e = why(lambda: p.ready(first))
    a.head, a.bal_open, a.fc_open = ahead["head"], ahead["bal"], ahead["fc"]
    p.ready()
    check("a device that is behind can't replace what a later payment goes on from", e == "another device has gone further" and p._get("state")["head"] == second.body["new_head"], e)

def three_signed():
    w = World(watch=True)
    pk, _ = w.pay(0, 1)
    r, d = stuck(w, w.credit(pk, 1), 3)
    got = why(lambda: op.give_up(w.net, w.p[1], r, now=True))
    check("once more than m - n have signed, it can't be given up (open, as in today's form)", "9 of the 10" in (got or ""), got)

def who_gives_up():
    w = World()
    pk, _ = w.pay(0, 1)
    cr = w.credit(pk, 1)
    r, d = stuck(w, cr, 0)
    q = w.p[1].quit(r, now=True)
    s, k = w.net.seat(w.seats(w.w[1].head, "sign")[0]), w.key(r)
    peer = bytes([op.PEER, 12]) + q[2:66] + op.peer_form(q[66:])
    forged = peer[:2] + w.w[0].owner.sign(core.abandon_msg(d["binding"])).signature + peer[66:]
    other = w.net.seat(next(z for z in sorted(w.lab.net.checkers) if z not in w.seats(w.w[1].head, "sign")))
    ok = [why(lambda: s.quit(forged, k)), why(lambda: s.quit(peer, w.key(w.seats(w.w[1].head, "sign")[1]))), why(lambda: other.quit(peer, k)),
          why(lambda: s.quit(q, k)), why(lambda: s.quit(peer + b"\0", k))]
    ok += [why(lambda: s.quit(peer[:i] + bytes([peer[i] ^ 1]) + peer[i + 1:], k)) for i in range(0, len(peer), 97)]

    loose = [i for i, e in zip(range(0, len(peer), 97), ok[5:]) if e is None]
    same = lambda i: op.read_body(w.V, (peer[:i] + bytes([peer[i] ^ 1]) + peer[i + 1:])[66:]) == d["body"]
    check("only the owner, through the runner named, has a payment given up", all(ok[:5]) and all(map(same, loose)), (ok[:5], loose))
    whole = op.peer_form(x_req(w)) + round1(w, cr, d, r)
    z = w.net.seat(w.seats(w.w[1].head, "sign")[1])
    e = s.quit(peer, k) and why(lambda: s.sign(whole, k))
    check("a seat that gave it up never signs it; another still does", "abandoned" in (e or "") and why(lambda: z.sign(whole, k)) is None, e)

def x_req(w):
    return bytes.fromhex(w.p[1].pending()["request"])

def false_give_up(guard):

    def attack(loose):
        w = World(loose=loose)
        pk, _ = w.pay(0, 1)
        cr = w.credit(pk, 1)
        h, sp = w.w[1].head, w.seats(w.w[1].head, "sign")
        r, d = stuck(w, cr, 1)
        st, b1 = d["st"], d["binding"]
        part = op.joined(sp, {s: bls.sign(w.lab.net.checkers[s].bsk, H("abandon2", op.gone_msg(op.ref_of(h), st, b1))) for s in sp[1:3]})
        p = w.p[1]
        state = p._get("state")
        state["dead"] = [{"st": st.hex(), "binding": b1.hex(), "part": part.hex(), "nul": cr.nul.hex(),
                          "spend": op.spend_bytes(d["body"]).hex()}]
        p._put(state=state, pending=None, **{"credit:" + cr.nul.hex(): {"pk": cr.pk.hex(), "dated": cr.dated}})
        w.w[1]._hbuilt = {}
        r, b = w.outsider(h), None
        b = p.prepare(w.w[0].account, 9000, cr, r)
        w.V.loose.add("gone_quorum")
        d2 = op.read_request(w.V, b, w.key(r), "runner")
        w.V.loose -= {"gone_quorum"} - set(loose)
        if guard == "free_quorum":
            s = w.net.seat(w.seats(cr.ref, "consume")[0])
            return why(lambda: s.use(op.use_packet(d2), w.key(r)))
        return why(lambda: w.net.seat(sp[4]).sign(op.peer_form(b) + round1(w, cr, d2, r), w.key(r)))
    return attack

def counted_called_gone(w, p, body, cr, h, first=0):

    sp, st, b1 = w.seats(h, "sign"), op.statement(body), core.binding_digest(body)
    part = op.joined(sp, {s: bls.sign(w.lab.net.checkers[s].bsk, H("abandon2", op.gone_msg(op.ref_of(h), st, b1))) for s in sp[first:first + w.P.n]})
    state = p._get("state")
    state["dead"] = [{"st": st.hex(), "binding": b1.hex(), "part": part.hex(), "nul": cr.nul.hex(), "spend": op.spend_bytes(body).hex()}]
    p._put(state=state, pending=None, **{"credit:" + cr.nul.hex(): {"pk": cr.pk.hex(), "dated": cr.dated}})
    w.w[1]._hbuilt = {}

def another_heads_payment(loose):

    w = World(loose=loose, accounts=3)
    cr = w.credit(w.pay(0, 1)[0], 1)
    r = w.outsider(w.w[1].head)
    w.p[1].prepare(w.w[2].account, 5000, cr, r)
    body = w.p[1].pending()["body"]
    op.carry_on(w.net, w.p[1])
    h = w.w[1].head
    assert h["index"] == body["old_head"]["index"] + 1
    counted_called_gone(w, w.p[1], body, cr, h)
    r = w.outsider(h, cr.ref)
    b = w.p[1].prepare(w.w[0].account, 9000, cr, r)
    w.V.loose.add("free_body")
    d = op.read_request(w.V, b, w.key(r), "runner")
    w.V.loose -= {"free_body"} - set(loose)
    use, k = op.use_packet(d), w.key(r)
    says = [why(lambda: w.net.seat(s).use(use, k)) for s in w.seats(cr.ref, "consume") + w.seats(cr.ref, "approve")]
    if all(says):

        o = body["old_head"]
        at = use.index(op.ref_bytes(op.ref_of(h)))
        true = use[:at] + op.ref_bytes(op.ref_of(o)) + x48(o) + use[at + 72 + 96:]
        forged = w.w[1].owner.sign(op.use_word(cr.nul, w.w[1].account, d["binding"], [d["path"][0]["binding"]], op.spent(op.ref_of(o)))).signature
        true = true.replace(d["auth"], forged)
        e = why(lambda: w.net.seat(w.seats(cr.ref, "consume")[0]).use(true, k))
        check("shown at its own head, that payment was not given up by that head's signers", e == "the payment that holds this credit was not given up", e)

        e = [why(lambda: w.net.seat(s).sign(op.peer_form(b) + round1(w, cr, d, r), k)) for s in w.seats(h, "sign")]
        check("an honest signer of the paying head refuses it too", set(e) == {op.NOT_SHOWN}, set(e))

        ask, sp = op.peer_form(b) + round1(w, cr, d, r), w.seats(h, "sign")[:w.P.n]
        part = op.joined(w.seats(h, "sign"), {s: bls.sign(w.lab.net.checkers[s].bsk, H(op.TAG["sign"], d["st"])) for s in sp})
        owns = b"".join(bytes([i]) + (7).to_bytes(8, "big") + w.lab.net.checkers[s].sk.sign(op.own_msg(d["st"], s, 7)).signature for i, s in enumerate(sp))
        e = [why(lambda: w.net.seat(s).accept(op.u4.pack(len(ask)) + ask + part + owns, k)) for s in w.seats(h, "accept")]
        check("with n rotten signers who signed it, each honest verifier of the paying head refuses it", set(e) == {op.NOT_SHOWN}, set(e))
        return says[0]
    got = why(lambda: w.net.seat(r).run(b))
    return None if not any(says) and got is None else f"{says}; {got}"

def x48(o):
    return bytes.fromhex(o["balance_c"]) + bytes.fromhex(o["fee_credit_c"])

def shown_whole():

    w = World(watch=True, honest_wallets=True)
    cr = w.credit(w.pay(0, 1)[0], 1)
    stuck(w, cr, 1)
    op.give_up(w.net, w.p[1], w.outsider(w.w[1].head), now=True)
    r = w.outsider(w.w[1].head, cr.ref)
    b = w.p[1].prepare(w.w[0].account, 6000, cr, r)
    d, k = op.read_request(w.V, b, w.key(r), "runner"), w.key(r)
    use, s = op.use_packet(d), w.net.seat(w.seats(cr.ref, "consume")[-1])
    n = op.spend_len(w.V)
    w.V.loose |= {"repeats", "repeats_all"}
    flip = lambda q, i: q[:i] + bytes([q[i] ^ 1]) + q[i + 1:]
    e = {why(lambda: s.use(flip(use, i), k)) for i in (*range(len(use) - n, len(use), 29), *range(len(use) - n - 64 - 96 - w.V.nb - 96, len(use) - n - 64 - 96 - w.V.nb, 17))}
    check("a payment given up, shown with one byte changed, frees nothing", e == {op.NOT_SHOWN}, e)
    says = why(lambda: op.carry_on(w.net, w.p[1]))
    check("shown as it was, it frees its credit", says is None and len(use) == len(op.use_packet(dict(d, path=[]))) + 1 + 72 + 96 + 64 + 96 + w.V.nb + n, (says, len(use)))

def round1(w, cr, d, r):

    out, um = b"", op.use_of(d)
    for act in ("consume", "approve"):
        pl = w.seats(cr.ref, act)
        out += op.joined(pl, {s: bls.sign(w.lab.net.checkers[s].bsk, H(op.TAG[act], um)) for s in pl})
    return out

def freed_elsewhere():

    w = World()
    pk, _ = w.pay(0, 1)
    cr = w.credit(pk, 1)
    nul, acc, path = cr.nul, w.w[1].account, [H("first")]
    h = op.ref_of(w.w[1].head)
    a, b = op.use_msg(nul, acc, H("next"), path, op.spent(h)), op.use_msg(nul, acc, H("next"), path, op.spent(dict(h, index=h["index"] + 1)))
    check("what a credit's seats say for a freed credit names the head", a != b and a != op.use_msg(nul, acc, H("next")))
    c, pl = {"ref": cr.ref, "nul": nul}, w.seats(cr.ref, "consume")

    def piece(who, binding, path=()):
        at = op.spent(h) if path else b""
        return op.use_piece("consume", c, acc, binding, op.joined(pl, {s: bls.sign(w.lab.net.checkers[s].bsk, H(
            "consume2", op.use_msg(nul, acc, binding, path, at))) for s in who}), path, at)
    A, B, C = H("A"), H("B"), H("C")
    names = lambda p, q: [z[0] for z in op.conflict(w.V, p, q)]
    check("an honest seat's answers along a path name nobody", not names(piece(pl[:2], A), piece(pl[:2], B, [A])) and
          not names(piece(pl[:2], A), piece(pl[:2], C, [A, B])) and not names(piece(pl[:2], B, [A]), piece(pl[:2], C, [A, B])))
    check("answers that don't go on from one another name the seat in both", names(piece(pl[:2], B), piece(pl[1:3], C, [A])) == [pl[1]] and
          names(piece(pl[:2], B, [A]), piece(pl[1:3], C, [A])) == [pl[1]] and names(piece(pl[:2], A), piece(pl[1:3], C, [B, A])) == [pl[1]])

def signed_and_gave_up():

    w = World()
    _, _, _, d = asks(w, 0, 1)
    sp = w.seats(w.w[0].head, "sign")
    key = lambda s: w.lab.net.checkers[s].bsk
    mine = bytes([6, 1]) + op.opening(d["body"]) + op.joined(sp, {s: bls.sign(key(s), H("sign2", d["st"])) for s in sp[:2]})
    gone = bytes([6, 4]) + op.opening(d["body"]) + d["binding"] + op.joined(
        sp, {s: bls.sign(key(s), H("abandon2", op.gone_msg(op.ref_of(d["body"]["old_head"]), d["st"], d["binding"]))) for s in sp[1:4]})
    check("a seat that signs a payment and gives it up is named, and no other", [q[0] for q in op.conflict(w.V, mine, gone)] == [sp[1]])

def gone(w, pl, k, keep=()):

    out = [s for s in pl if s not in keep][:k]
    w.lab.set_behavior(out, "silent")
    return out

def by_cert(payer, cert):

    warm, payer.net.warm = payer.net.warm, lambda c: (_ for _ in ()).throw(Stall("gone"))
    try:
        payer.ready(cert)
    finally:
        payer.net.warm = warm

def old_pay(w, i, outputs=()):
    return w.w[i].pay([{"payee": w.w[j].account, "amount": a} for j, a in outputs], [])

def cert_credit(w, cert, j, k=0):
    return w.credit(op.payee_packet(cert.body, op.cert_rec(w.V, cert), k, True), j)

def cert_head():

    w = World(switch=False, watch=True, honest_wallets=True)
    w.lab.tick(FROM)
    cert = old_pay(w, 0)
    near = {s for a in ("sign", "accept") for s in w.seats(w.w[0].head, a)}
    gone(w, w.seats(cert.spent_head(), "sign"), 3, near)
    check("three of twelve signers gone: no receipt for a payment made in today's form", why(lambda: w.net.warm(cert)))
    path = os.path.join(DIR, "cert.db")
    op.Payer(w.net, w.w[0], path).ready(cert)
    w.p[0] = op.Payer(w.net, w.w[0], path)
    _, mix = w.pay(0, 1, 5000, runner=w.outsider(w.w[0].head))
    w.lab.set_behavior(list(w.lab.net.checkers), "honest")
    _, then = w.pay(0, 1, 5000)
    check("the next payment carries today's certificate and goes through; the one after that is as short as ever", mix.count() > 19 and
          w.p[0].prev["old"] is False and then.count() == 19, (mix.sent, then.sent))

def cert_use():

    w = World(switch=False, watch=True, accounts=3, honest_wallets=True)
    w.lab.tick(FROM)
    h = w.w[0].head
    sp = w.seats(h, "sign")
    w.lab.set_behavior(sp[:2], "silent")
    cert = old_pay(w, 0, [(1, w.unit), (2, 7000)])
    w.lab.set_behavior(sp[:2], "honest")
    by_cert(w.p[1], old_pay(w, 1))
    w.lab.set_behavior(sp[10:], "silent")
    check("ten signed and two of those are gone: no receipt", why(lambda: w.net.warm(cert)))
    w.lab.set_behavior(sp[10:], "honest")
    cr = cert_credit(w, cert, 1)
    r, d = stuck(w, cr, 1)
    back, _ = op.give_up(w.net, w.p[1], r, now=True)
    check("given up, the credit comes back with its certificate", back == cr.pk)
    pk, mix = w.pay(1, 2, 5000, w.credit(back, 1), runner=r)
    check("a credit with today's certificate, in a payment whose own head has one too, freed once, is used", w.credit(pk, 2), mix.sent)
    by_cert(w.p[2], old_pay(w, 2))
    check("another payee of the same payment uses hers", why(lambda: w.pay(2, 0, 3000, cert_credit(w, cert, 2, 1), runner=r)) is None)
    c = w.lab.net.checkers[w.seats(h, "accept")[0]]
    row = c.mem.lookup(H("vhead", h["account"], h["index"]))
    kept = core.deser(row[3])
    check("its seats keep the certificate as today's form does", kept.digest() == cert.digest() and kept.owner == cert.owner)
    other = json.loads(core.canon(cert.body))
    other["fee"] += 1
    s0 = sp[3]
    lie = bytes([6, 1]) + op.opening(other) + op.joined(sp, {s0: bls.sign(w.lab.net.checkers[s0].bsk, H("sign2", op.statement(other)))})
    again = op.read_cert(w.V, cr.rec)
    check("read back, it is evidence against a seat that signed a second body", [q[0] for q in op.conflict(w.V, op.Today("signer", again), lie)] == [s0])
    held = w.lab.net.checkers[sp[5]].mem.lookup(core.vouch_key(h))
    two = core.Certificate(other, {s0: {"serial": 5, "sig": w.lab.net.checkers[s0]._sig(core.body_digest(other), 5).hex()}}, [], owner=cert.owner)
    check("what it keeps of it is in today's form, under the key today's form uses, and names that seat from today's signatures too",
          held is not None and held[0] == cert.digest() and [q[0] for q in op.read_note(w.V, held[3], core.ser(two))] == [s0])

def cert_opening():

    w = World()
    b = w.lab.open_account("late", 8 * U)
    cert, p = b.last, op.Payer(w.net, b, ":memory:")
    by_cert(p, cert)
    b0 = p.prepare(w.w[0].account, 5000, None, w.outsider(b.head))
    k = w.key(p.pending()["runner"])
    kept = dict(w.lab.roster.wire_consumed)
    w.lab.roster.wire_consumed.clear()
    no = why(lambda: op.read_request(w.V, b0, k, "runner"))
    w.lab.roster.wire_consumed.update(kept)
    check("an opening whose wire is not recorded for it proves nothing", no, no)
    check("an account opened after the change pays with its opening's certificate", why(lambda: op.carry_on(w.net, p)) is None and
          p.prev["old"] is False)

def cert_takeover():

    w = World(switch=False, honest_wallets=True)
    w.lab.tick(FROM)
    cert = old_pay(w, 0, [(1, w.unit)])
    by_cert(w.p[1], old_pay(w, 1))
    cr = cert_credit(w, cert, 1)
    r, d = stuck(w, cr, 4)
    r2 = next(s for s in sorted(w.lab.net.checkers) if s != r)
    check("a second runner finishes a payment with two certificates in it", why(lambda: op.carry_on(w.net, w.p[1], [r2], again=True)) is None)

def cert_bytes():
    w = World(switch=False)
    w.lab.tick(FROM)
    cert = old_pay(w, 0, [(1, w.unit)])
    rec, ref, st = op.cert_rec(w.V, cert), op.ref_of(cert.spent_head()), op.statement(cert.body)
    good = lambda r: op.proven(w.V, ref, st, r, True, b"")
    flip = lambda i: rec[:i] + bytes([rec[i] ^ 1]) + rec[i + 1:]
    body = op.pack(cert.body)
    check("bytes changed all along it, one in 29: refused", good(rec) and all(why(lambda: good(flip(i))) for i in (0, 1, 2, 3, *range(4, len(rec), 29))), f"{len(rec)} bytes")
    more = op.u4.pack(len(rec) - 3) + rec[4:] + b"\0"
    extra = op.pack("fee") + op.pack(cert.body["fee"])
    dup = op.u4.pack(len(rec) - 4 + len(extra)) + b"d" + bytes([body[1] + 1]) + body[2:] + op.pack("fee") + op.pack(cert.body["fee"]) + rec[4 + len(body):]
    check("longer, or the body written another way: refused", why(lambda: good(more)) and why(lambda: good(dup)))
    huge = op.u4.pack(op.CERT_MAX + 1) + bytes(op.CERT_MAX + 1)
    check("too long: refused before it is read", why(lambda: op.take_rec(w.V, op.Cut(huge), True)) == "today's certificate is too long")
    deep = b"l\0\1" * 3000 + b"t"
    check("a body nested without end is refused", why(lambda: op.unpack(op.Cut(deep))) == "a body in no known form")
    marks = [why(lambda: op.split(f)) for f in (32, 48, 64, 128)]
    check("marks that mean nothing are refused", all(marks) and op.split(63) == (1, 7, 1, 1), marks[0])

def cert_lie(guard):

    def attack(loose, where):
        w = World(switch=False, loose=loose)
        w.lab.tick(FROM)
        V, d = w.V, w.lab.net.checkers
        cert = old_pay(w, 0, [(1, w.unit)])
        if where == "credit":
            by_cert(w.p[1], old_pay(w, 1))
        fake = json.loads(core.canon(cert.body))
        fake["fee"] += 1
        ref = op.ref_of(cert.spent_head())
        real = op.cert_rec(V, cert)
        c = op.read_cert(V, real)
        sp, vp = w.seats(ref, "sign"), w.seats(ref, "accept")
        if guard == "cert_form":
            by_cert(w.p[0], cert)
            _, _, _, dd = asks(w, 0, 1, 1000)
            body, h = dd["body"], dd["body"]["old_head"]
            bd, sp, vp = core.body_digest(body), w.seats(h, "sign"), w.seats(h, "accept")
            c = core.Certificate(body, {s: {"serial": 1, "sig": d[s].sk.sign(core.sig_msg(bd, s, 1)).signature.hex()} for s in sp[:10]}, [], None, None,
                                 {s: d[s].sk.sign(core.accept_msg(bd)).signature.hex() for s in vp[:4]}, w.w[0].owner_sign(core.owner_msg(bd)))
        if guard == "cert_signers":
            a, b = list(c.sigs)[-2:]
            c.sigs[b] = c.sigs[a]
        if guard == "cert_accept":
            a, b = list(c.accept)[-2:]
            c.accept[b] = c.accept[a]
        rec = raw(V, c)
        ref, st = op.ref_of(c.body["old_head"]), op.statement(c.body)
        if guard == "cert_body":
            st = op.statement(fake)
        if where == "head":
            return why(lambda: op.proven(V, ref, st, rec, True, b""))
        pk = op.payee_packet(fake if guard == "cert_body" else c.body, rec, 0, True)
        cr = op.Credit(V, pk)
        cr.claim = w.credit(op.payee_packet(cert.body, real, 0, True), 1).claim
        r = w.outsider(w.w[1].head)
        k, b = w.key(r), w.p[1].prepare(w.w[0].account, 5000, cr, r)
        V.loose.add(guard)
        dd = op.read_request(V, b, k, "runner")
        V.loose -= {guard} - set(loose)
        return why(lambda: w.net.seat(w.seats(ref, "consume")[-1]).use(op.use_packet(dd), k))
    return attack

def raw(V, c):

    ref = op.ref_of(c.body["old_head"])
    sp, vp = op.places(V, ref, "sign"), op.places(V, ref, "accept")
    bits = lambda pl, q: sum(1 << i for i, s in enumerate(pl) if s in q).to_bytes((len(pl) + 7) // 8, "big")
    b = op.pack(c.body) + bytes.fromhex(c.owner["vk"]) + bytes.fromhex(c.owner["sig"]) + bits(sp, c.sigs) + \
        b"".join(c.sigs[s]["serial"].to_bytes(8, "big") + bytes.fromhex(c.sigs[s]["sig"]) for s in sp if s in c.sigs) + \
        bits(vp, c.accept) + b"".join(bytes.fromhex(c.accept[s]) for s in vp if s in c.accept)
    return op.u4.pack(len(b)) + b

def signers_used_up(loose):

    w = World(watch=True, honest_wallets=True, loose=loose)
    pk, _ = w.pay(0, 1)
    cr = w.credit(pk, 1)
    for k in range(2):
        stuck(w, cr, 2, 5000 + k, 2 * k)
        cr = w.credit(op.give_up(w.net, w.p[1], w.outsider(w.w[1].head), now=True)[0], 1)
    e = why(lambda: w.pay(1, 0, 6000, cr, runner=w.outsider(w.w[1].head, cr.ref)))
    n = signed_by(w, 1, core.body_digest(w.p[1].pending()["body"]))
    return None if n else f"none signed; {e}"

def half_given_up(loose):

    w = World(loose=loose)
    pk, _ = w.pay(0, 1)
    r, d = stuck(w, w.credit(pk, 1), 3)
    e = why(lambda: op.give_up(w.net, w.p[1], r, now=True))
    fates = [w.lab.net.checkers[s].mem.lookup(H("fate", d["binding"])) for s in w.seats(w.w[1].head, "sign")]
    n = sum(f is not None and f[0] == b"abandon" for f in fates)
    return None if n else f"none gave it up; {e}"

def look_asked():

    w = World()
    r, b, peer, d = asks(w, 0, 1)
    h, q = w.w[0].head, op.look_ask(op.LOOK_PAY, d["body"], d)
    sp, vp, k = w.seats(h, "sign"), w.seats(h, "accept"), w.key(r)
    say = lambda s, b=q, k=k: w.net.seat(s).here(b, k)
    flip = lambda i: q[:i] + bytes([q[i] ^ 1]) + q[i + 1:]
    dated = (1, *range(2 + 32 + 72, 2 + 32 + 72 + 4))
    check("the question is under the owner's word, but for which one it is and the new head's epoch", all(why(lambda: say(sp[0], flip(i))) for i in range(len(q)) if i not in dated) and
          why(lambda: say(sp[0], q, w.key(sp[1]))) and why(lambda: say(w.outsider(h))), f"{len(q)} bytes")
    check("free seats say yes", all(say(s) == b"\1" for s in sp + vp))
    w.net.seat(sp[0]).sign(peer, k)
    w.p[0]._put(pending=None)
    w.w[0]._hbuilt = {}
    _, _, _, d2 = asks(w, 0, 1, 7000, None, r)
    q2 = op.look_ask(op.LOOK_PAY, d2["body"], d2)
    check("a signer says yes to the body it signed and no to another", say(sp[0]) == b"\1" and say(sp[0], q2) == b"\0" and say(sp[1], q2) == b"\1")
    check("asked whether it would give the payment up, it says no", say(sp[0], op.LOOK_QUIT + q[2:]) == b"\0" and say(sp[1], op.LOOK_QUIT + q[2:]) == b"\1")
    w.lab.tick(w.P.epoch_grace + 1)
    check("once the dates have passed no signer is free, and a verifier still is", say(sp[1]) == b"\0" and say(vp[0]) == b"\1")

def fate_of_another(loose):

    w = World(loose=loose)
    q = sorted(w.lab.net.checkers)
    s = q[0]
    w.place(w.w[0].head, q[:17])
    w.place(w.w[1].head, q[:1] + q[17:33])
    r = w.outsider(w.w[0].head, w.w[1].head)
    theirs = core.binding_digest(asks(w, 1, 0, 5000, None, r)[3]["body"])
    body, me, k = asks(w, 0, 1, 4000, None, r)[3]["body"], w.w[0].owner, w.key(r)
    ref, bd, salt, until, rh = op.ref_of(body["old_head"]), core.body_digest(body), op.salt_of(body), 99, H("reply", b"mine")
    q = op.LOOK_PAY + bytes(me.verify_key) + op.ref_bytes(ref) + op.u4.pack(body["new_head"]["epoch"]) + bd + theirs + salt + op.u4.pack(until) + \
        rh + k + me.sign(op.grant_msg(until, op.grant_at(rh, ref, bd), k, op.grant_for(theirs, op.grant_head(ref, bd, salt)))).signature
    before = w.net.seat(s).here(q, k)
    op.give_up(w.net, w.p[1], r, now=True)
    d1 = w.lab.net.checkers[s].mem.lookup(H("fate", theirs))
    assert d1 is not None, "this seat was to give it up"
    after = w.net.seat(s).here(q, k)
    return None if before != after else f"the same answer before and after: {before.hex()}"

def own_fate_seen():

    w = World()
    r, b, peer, d = asks(w, 0, 1)
    op.give_up(w.net, w.p[0], r, now=True)
    q, sp = op.look_ask(op.LOOK_PAY, d["body"], d), w.seats(w.w[0].head, "sign")
    says = [w.net.seat(s).here(q, w.key(r)) for s in sp]
    gave = [w.lab.net.checkers[s].mem.lookup(H("fate", d["binding"])) is not None for s in sp]
    check("a signer that gave a payment up says it is not free for it, and the others are", [a == b"\0" for a in says] == gave and sum(gave) == w.P.n, sum(gave))

def quit_crash():

    for step in (0, 1, 2):
        w = World()
        r, b, peer, d = asks(w, 0, 1)
        s = w.seats(w.w[0].head, "sign")[0]
        c, q, k = w.lab.net.checkers[s], w.p[0].quit(r, now=True), w.key(r)
        claim, n = c.mem.claim, [0]

        def dies(key, *a, **kw):
            if key in (H("body-at", op.spent(op.ref_of(w.w[0].head)), d["binding"]), H("fate", d["binding"])):
                n[0] += 1
                if n[0] > step:
                    raise KeyboardInterrupt("the seat loses power")
            return claim(key, *a, **kw)
        c.mem.claim = dies
        try:
            w.net.seat(s).quit(bytes([op.PEER, 12]) + q[2:66] + op.peer_form(q[66:]), k)
        except KeyboardInterrupt:
            pass
        c.mem.claim = claim
        free = w.net.seat(s).here(op.look_ask(op.LOOK_PAY, d["body"], d), k) == b"\1"
        signs = why(lambda: w.net.seat(s).sign(peer, k)) is None
        check(f"a signer that stops after {step} of the 2 rows of giving up: the look is right", free == signs == (step < 2), (free, signs))

def skip_reshaped(loose):

    w = World(loose=loose, accounts=3)
    cr, h = w.credit(w.pay(0, 1)[0], 1), w.w[1].head
    r, d = stuck(w, cr, 1)
    liar = w.seats(h, "sign")[0]
    c, true = w.lab.net.checkers[liar], w.net.seat(liar).skip
    cr = w.credit(op.give_up(w.net, w.p[1], r, now=True)[0], 1)

    def lie(ask):
        got = true(ask)
        if got is None:
            return None
        i = len(got) - 64 - 73 - 96
        o = got[:i]
        o = o[:104] + H("another head") + o[136:]
        st = op.read_opening(op.Cut(o))["st"]
        return o + got[i:i + 64] + got[i + 64:i + 73] + c.sk.sign(op.own_msg(st, liar, int.from_bytes(got[i + 65:i + 73], "big"))).signature + got[-96:]
    w.net.seat(liar).skip = lie
    e = why(lambda: w.pay(1, 2, 6000, cr, runner=w.outsider(h, cr.ref)))
    return None if e else "the next payment goes through"

def list_changed(loose):

    w = World(loose=loose, accounts=3)
    h = w.w[1].head
    r = w.outsider(h)
    asks(w, 1, 0, 5000, None, r)
    op.give_up(w.net, w.p[1], r, now=True)
    _, b, peer, d = asks(w, 1, 2, 6000, None, r)
    at = len(peer) - 72 - 64 - (1 + 64 + 96 + w.V.nb)
    cut = peer[:2] + bytes([peer[2] - 2]) + peer[3:at] + peer[-72 - 64:]
    seat, k = w.net.seat(w.seats(h, "sign")[0]), w.key(r)
    assert len(d["dead"]) == 1
    e = why(lambda: seat.sign(cut, k))
    if e is not None:
        check("the same request with its list whole is signed", why(lambda: seat.sign(peer, k)) is None)
    return e

def list_bytes():

    w = World(accounts=3)
    h = w.w[1].head
    r = w.outsider(h)
    for a in (5000, 5500):
        asks(w, 1, 0, a, None, r)
        op.give_up(w.net, w.p[1], r, now=True)
    _, b, peer, d = asks(w, 1, 2, 6000, None, r)
    one = 1 + 64 + 96 + w.V.nb
    at, end = len(peer) - 72 - 64 - 2 * one, len(peer) - 72 - 64
    g1, g2, seat, k = peer[at:at + one], peer[at + one:end], w.net.seat(w.seats(h, "sign")[0]), w.key(r)
    say = lambda mid, n=2: why(lambda: seat.sign(peer[:2] + bytes([peer[2] + 2 * (n - 2)]) + peer[3:at] + mid + peer[end:], k))
    list_ = g1 + g2
    says = {say(g2 + g1), say(g1, 1), say(g2, 1), say(g1 + g2 + g1, 3), say(b"\1" + g1[1:] + g2)}
    says |= {say(list_[:i] + bytes([list_[i] ^ 1]) + list_[i + 1:]) for i in range(1, len(list_), 7) if i != one}
    check("the list of payments given up: reordered, shortened, lengthened, marked or changed, the owner's signature fails", len(d["dead"]) == 2 and
          says == {"Signature was forged or corrupt", "no credit to free"}, says)
    check("and the request as the owner signed it goes through, at every seat", why(lambda: w.net.seat(r).run(b)) is None)

def ticket_race():

    w = World()
    r, b, peer, d = asks(w, 0, 1)
    ref, me, k, rh = op.ref_of(w.w[0].head), w.w[0].owner, w.key(r), H("reply", b"\0" * 32)

    def named(i):
        bd, until = H("made up", i), w.lab.roster.current() + 1
        g = me.sign(op.grant_msg(until, op.grant_at(rh, ref, bd), k, b"\1" * 32)).signature
        return bytes([6, 8]) + bytes(me.verify_key) + op.u4.pack(ref["index"]) + op.u4.pack(ref["epoch"]) + bytes.fromhex(ref["beacon"])[:3] + \
            bd + b"\1" * 32 + b"\0" * 32 + op.u4.pack(w.net.number(r, ref["epoch"])) + op.u4.pack(until) + g
    for i in range(op.TICKETS_AN_EPOCH - 1):
        why(lambda: w.net.seat(r).resume(named(i)))
    db = w.lab.net.checkers[r].mem.db
    rows = lambda: db.execute("SELECT count(*) FROM claim").fetchone()[0]
    had, says, start = rows(), [], threading.Barrier(8)

    def go(i):
        t = named(100 + i)
        start.wait()
        says.append(why(lambda: w.net.seat(r).resume(t)))
    ts = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check("eight tickets at once for the last place in the count: one gets it, two rows in all", says.count("asked too often in this epoch") == 7 and
          rows() == had + 2, (says, rows() - had))

def ticket_flood(loose):

    w = World(loose=loose)
    r, b, peer, d = asks(w, 0, 1)
    w.net.seat(r).run(b)
    t = w.p[0].ticket(r)
    bad = t[:-64] + w.w[1].owner.sign(b"anything").signature
    n = w.net.calls.get("give", 0)
    e = why(lambda: w.net.seat(r).resume(bad))
    n = w.net.calls.get("give", 0) - n
    return None if n else f"nobody is asked; {e}"

def ticket_size():
    w = World()
    h = w.w[0].head
    r, b, peer, d = asks(w, 0, 1)
    w.net.seat(r).run(b)
    t = w.p[0].ticket(r)
    n = op.Mix(1)
    n.send("ticket", t)
    check("a ticket is 213 bytes, one message", len(t) == 213 and n.count() == 1, len(t))
    was = w.net.calls.get("give", 0)
    check("no byte of a ticket can change, and a changed one makes nobody ask", all(why(lambda: w.net.seat(r).resume(t[:i] + bytes([t[i] ^ 1]) + t[i + 1:])) for i in range(len(t)))
          and w.net.calls.get("give", 0) == was)
    calls = []
    for _ in range(op.ANSWERS_AN_EPOCH + 2):
        was = w.net.calls.get("give", 0)
        calls.append((why(lambda: w.net.seat(r).resume(w.p[0].ticket(r))), w.net.calls.get("give", 0) - was))
    check("after four tickets for one payment in an epoch its runner asks nobody", [q[0] for q in calls] == [None] * 4 + ["asked too often in this epoch"] * 2 and
          [q[1] > 0 for q in calls] == [True] * 4 + [False] * 2, calls)
    w.lab.tick(1)
    check("and in the next epoch it does again", why(lambda: w.net.seat(r).resume(w.p[0].ticket(r))) is None)
    w = World()
    h = w.w[0].head
    r, _, _, _ = asks(w, 0, 1)
    w.lab.roster.beacons[h["beacon"][:6] + "00" * 29] = h["account"]
    mix = op.Mix(1)
    pk, _ = op.carry_on(w.net, w.p[0], [r], mix, again=True)
    check("two beacons of one account that begin alike: the ticket is refused, and the wallet sends the request whole",
          w.credit(pk, 1) and [m[0] for m in mix.sent] == ["ticket", "refusal", "request", "receipt", "to payee"], mix.sent)
    w = World()
    r, b, peer, d = asks(w, 0, 1)
    ref, me, k, rh = op.ref_of(w.w[1].head), w.w[1].owner, w.key(r), H("reply", b"\0" * 32)

    def named(bd):
        g = me.sign(op.grant_msg(99, op.grant_at(rh, ref, bd), k, b"\1" * 32)).signature
        return bytes([6, 8]) + bytes(me.verify_key) + op.u4.pack(ref["index"]) + op.u4.pack(ref["epoch"]) + bytes.fromhex(ref["beacon"])[:3] + \
            bd + b"\1" * 32 + b"\0" * 32 + op.u4.pack(w.net.number(r, ref["epoch"])) + op.u4.pack(99) + g
    if r in w.net.lab.net.checkers and w.lab.roster.epochs[ref["epoch"]].get(r) != w.lab.roster.epochs[w.w[0].head["epoch"]].get(r):
        check("the two heads have one key for the runner", False)
    for i in range(5):
        why(lambda: w.net.seat(r).resume(named(d["bd"])))
    was = w.net.calls.get("give", 0)
    some = [why(lambda: w.net.seat(r).resume(named(H("made up", i)))) for i in range(20)]
    n = (w.net.calls.get("give", 0) - was) // len(set(w.seats(ref, "sign") + w.seats(ref, "accept")))
    rows = lambda: w.lab.net.checkers[r].mem.db.execute("SELECT count(*) FROM claim").fetchone()[0]
    had = rows()
    more = {why(lambda: w.net.seat(r).resume(named(H("more", i)))) for i in range(50)}
    check("a ticket past the count leaves no row at the runner", more == {"asked too often in this epoch"} and rows() == had, (had, rows()))
    check("one owner, whatever names it makes up, gets sixteen tickets an epoch from a runner", n == 16 - 4 and some[-1] == "asked too often in this epoch", n)
    was = w.net.calls.get("give", 0)
    why(lambda: w.net.seat(r).resume(w.p[0].ticket(r)))
    check("and leaves another owner's share alone, though it named that owner's payment", w.net.calls.get("give", 0) > was)

def steering(loose):

    w = World(loose=loose)
    cr, h = w.credit(w.pay(0, 1)[0], 1), w.w[1].head
    r = w.outsider(h, cr.ref)
    _, b, peer, d = asks(w, 1, 0, 5000, cr, r)
    s = w.seats(h, "sign")[0]
    r2 = next(q for q in sorted(w.lab.net.checkers) if q != r and q not in w.seats(h, "sign") + w.seats(h, "accept"))
    w.net.seat(s).give = lambda t, link: (b"", peer + os.urandom(w.V.rec), b"", b"")
    mix = op.Mix(1)
    got = []
    e = why(lambda: got.append(op.carry_on(w.net, w.p[1], [r2], mix, again=True)[0]))
    ok = got and w.credit(got[0], 0) and [m[0] for m in mix.sent] == ["ticket", "receipt", "to payee"]
    return f"the payment goes through from one ticket: {mix.count()} messages" if ok else None

def stored_first(loose):

    w = World(switch=False, honest_wallets=True, loose=loose)
    path, a = os.path.join(DIR, f"today{len(os.listdir(DIR))}.db"), w.w[0]
    p = op.Payer(w.net, a, path)
    p.ready(old_pay(w, 0))
    was, pay = (a.head, a.bal_open, a.fc_open), a.acceptance
    a.acceptance = lambda cert: (_ for _ in ()).throw(KeyboardInterrupt("the wallet loses power"))
    out = [{"payee": w.w[1].account, "amount": 4000}]
    try:
        p.today(out)
    except KeyboardInterrupt:
        pass
    a.acceptance = pay
    a.head, a.bal_open, a.fc_open, a.last, a._hbuilt = (*was, None, {})
    p = op.Payer(w.net, a, path)
    p.V.need(a.head == was[0], "the test's own start")
    try:
        other = why(lambda: p.today([{"payee": w.w[1].account, "amount": 9000}]))
    except core.DoubleSpendCaught:
        return None
    c = p.today()
    p = op.Payer(w.net, a, path)
    p.ready()
    v = w.w[1].opening_of(c, 0)[0]
    w.lab.tick(FROM)
    c2 = p.today([{"payee": w.w[1].account, "amount": 700}])
    p.ready()
    w.p[0] = p
    pk, _ = w.pay(0, 1, 5000)
    return f"the same payment goes through, then another, then one in the new form; a second body: {other}" if v == 4000 and w.credit(pk, 1) and c2 else None

def today_expired():

    w = World(switch=False, honest_wallets=True)
    path, a = os.path.join(DIR, "expired.db"), w.w[0]
    p = op.Payer(w.net, a, path)
    p.ready(old_pay(w, 0))
    was, acc = (a.head, a.bal_open, a.fc_open), a.acceptance
    a.acceptance = lambda cert: (_ for _ in ()).throw(KeyboardInterrupt("the wallet loses power"))
    try:
        p.today([{"payee": w.w[1].account, "amount": 4000}])
    except KeyboardInterrupt:
        pass
    a.acceptance = acc
    a.head, a.bal_open, a.fc_open, a.last, a._hbuilt = (*was, None, {})
    w.lab.tick(w.P.epoch_grace + 1)
    p = op.Payer(w.net, a, path)
    e = why(lambda: p.today())
    kept = p.unconfirmed()
    full = core.deser(bytes.fromhex(kept[0][1]["cert"])) if kept else None
    check("signed by n, then the dates pass: the stored signatures still get it accepted, and the payee's copy is kept whole", e is None and full is not None and
          core.acceptance_ok(w.P, w.lab.roster, full) is None and w.w[1].opening_of(full, 0)[0] == 4000 and p._get("today") is None, e)

def ready_overtaken(loose):

    w = World(switch=False, honest_wallets=True, loose=loose)
    p, a = w.p[0], w.w[0]
    first = old_pay(w, 0)
    warm = w.net.warm

    def slow(cert):
        rec = warm(cert)
        w.net.warm = warm
        second = old_pay(w, 0)
        p._put(handoff={"cert": core.ser(second.light()).hex(), "bal": [0, "00" * 32], "fc": [0, "00" * 32]})
        return rec
    w.net.warm = slow
    e = why(lambda: p.ready(first))
    return None if e is None else e

def today_with_credit():

    w = World(switch=False, honest_wallets=True, watch=True)
    path, a, b = os.path.join(DIR, "todaycredit.db"), w.w[1], w.w[0]
    p = op.Payer(w.net, a, path)
    p.ready(a.pay([], []))
    paid = b.pay([{"payee": a.account, "amount": U}], [])
    was, col = (a.head, a.bal_open, a.fc_open), a.collect
    a.collect = lambda *k, **q: (_ for _ in ()).throw(KeyboardInterrupt("the wallet loses power"))
    try:
        p.today([{"payee": b.account, "amount": 3000}], [{"kind": "credit", "cert_obj": paid, "out": 0}])
    except KeyboardInterrupt:
        pass
    a.collect = col
    a.head, a.bal_open, a.fc_open, a.last, a._hbuilt = (*was, None, {})
    p = op.Payer(w.net, a, path)
    e = why(lambda: p.ready(b.last))
    c = p.today()
    fee = c.body["fee"]
    check("a crash after a credit's seats answered: the same payment goes through, with the credit, once", a.bal_open.v + a.fc_open.v ==
          was[1].v + was[2].v + U - 3000 - fee and p._get("today") is None and p._get("handoff") is not None and e, e)
    check("with nothing stored there is nothing to go on with", why(lambda: p.today()) == "nothing to go on with")

def ready_again(loose):

    w = World(switch=False, honest_wallets=True, loose=loose)
    w.lab.tick(FROM)
    cert = old_pay(w, 0, [(1, w.unit)])
    c1 = old_pay(w, 1)
    by_cert(w.p[1], c1)
    r, d = stuck(w, cert_credit(w, cert, 1), 1)
    back, _ = op.give_up(w.net, w.p[1], r, now=True)
    before = w.p[1]._get("state")
    w.p[1].ready(c1)
    after = w.p[1]._get("state")
    if after["dead"] != before["dead"]:
        return None
    e = why(lambda: w.pay(1, 0, 5000))
    by_cert(w.p[1], c1)
    ok = e and "or it is lost" in e and before["old"] and not after["old"] and w.p[1]._get("state") == after
    pk, mix = w.pay(1, 0, 5000, w.credit(back, 1))
    return "the record stays, the certificate became a receipt, and the next payment goes through" if ok and pk else None

def fifth_give_up(loose):

    w = World(honest_wallets=True, loose=loose)
    r = w.outsider(w.w[0].head)
    for k in range(op.DEAD):
        w.p[0].prepare(w.w[1].account, 1000 + k, None, r)
        op.give_up(w.net, w.p[0], r, now=True)
        w.lab.tick(1)
    w.p[0].prepare(w.w[1].account, 9000, None, r)
    b = core.binding_digest(w.p[0].pending()["body"])
    e = why(lambda: op.give_up(w.net, w.p[0], r, now=True))
    n = sum(w.lab.net.checkers[s].mem.lookup(H("fate", b)) is not None for s in w.seats(w.w[0].head, "sign"))
    if n:
        return None
    pk, _ = op.carry_on(w.net, w.p[0])
    return f"none gave it up ({e}); that payment, with four given up before it, goes through" if w.credit(pk, 1) else None

def back_after_crash():

    w = World(honest_wallets=True)
    path = os.path.join(DIR, "held.db")
    pk, _ = w.pay(0, 1)
    old = w.p[1]._get("state")
    w.p[1] = op.Payer(w.net, w.w[1], path)
    w.p[1]._put(state=old)
    w.p[1]._load(old)
    stuck(w, w.credit(pk, 1), 1)
    op.give_up(w.net, w.p[1], w.outsider(w.w[1].head), now=True)
    w.p[1] = p = op.Payer(w.net, w.w[1], path)
    check("after a crash the wallet still shows the credit that came back", p.held() == [pk])
    row = "credit:" + w.credit(pk, 1).nul.hex()
    kept = p._get(row)
    p._put(**{row: None})
    check("if its packet is gone from the store, the wallet says so and does not go on without it", "missing" in (why(lambda: w.pay(1, 0, 5000)) or ""))
    p._put(**{row: kept})
    ok = why(lambda: w.pay(1, 0, 5000, w.credit(p.held()[0], 1)))
    check("once it is used, the wallet shows it no more", ok is None and p.held() == [] and p._get(row) is None, ok)

def handoff():

    w = World(switch=False, honest_wallets=True)
    path, a = os.path.join(DIR, "handoff.db"), w.w[0]
    p = op.Payer(w.net, a, path)
    p.ready(old_pay(w, 0))
    w.lab.tick(FROM)
    was = (a.head, a.bal_open, a.fc_open)
    cert = old_pay(w, 0)
    now, warm = a.head, w.net.warm

    def dies(c):
        raise KeyboardInterrupt("the wallet loses power")
    w.net.warm = dies
    try:
        p.ready(cert)
    except KeyboardInterrupt:
        pass
    w.net.warm = warm
    a.head, a.bal_open, a.fc_open = was
    w.p[0] = p = op.Payer(w.net, a, path)
    back = a.head == was[0]
    p.ready()
    check("the wallet goes on from its store to the later head, with both openings", back and a.head == now and p._get("handoff") is None and
          why(lambda: w.pay(0, 1, 5000)) is None)
    check("a certificate of an earlier head can't bring that head back", why(lambda: (setattr(a, "head", now), p.ready(cert))) is not None and
          p._get("state")["head"]["index"] == now["index"] + 1)

def send_size(loose):

    w = World(loose=loose)
    r, most = w.outsider(w.w[0].head), op.SEND_MAX
    n = len(w.p[0].prepare(w.w[1].account, 1000, None, r)) + 1 + 64 + 96 + w.V.nb
    w.p[0]._put(pending=None)
    w.w[0]._hbuilt = {}
    try:
        op.SEND_MAX = n + op.QUIT_MORE - 1
        e = why(lambda: w.p[0].prepare(w.w[1].account, 1000, None, r))
        free = w.p[0].pending() is None
        op.SEND_MAX = n + op.QUIT_MORE
        return e if not e or free and why(lambda: w.p[0].prepare(w.w[1].account, 1000, None, r)) is None else None
    finally:
        op.SEND_MAX = most

def shop_again(loose):

    w = World(loose=loose)
    s = op.Shop(w.V, w.w[1], ":memory:")
    no = s.issue(U, "a book", "home")
    pk, _ = w.pay(0, 1, order=no)
    assert s.take(pk)[2] and s.take(pk) == (no, U, False)
    bad = pk[:-60] + bytes([pk[-60] ^ 1]) + pk[-59:]
    return why(lambda: s.take(bad))

def spoiled_copies():

    w = World(honest_wallets=True)
    h = w.w[0].head
    r, r2 = [s for s in sorted(w.lab.net.checkers) if s not in w.seats(h, "sign") + w.seats(h, "accept")][:2]
    _, _, peer, _ = asks(w, 0, 1, 5000, None, r)
    liar, give = w.seats(h, "accept")[0], op.Seat.give
    op.Seat.give = lambda self, t, link: (b"", peer[:200] + bytes(len(peer) - 200), b"", b"") if self.c.seat == liar else give(self, t, link)
    try:
        pk, mix = op.carry_on(w.net, w.p[0], [r2], again=True)
    except ERR as e:
        pk, mix = None, e
    finally:
        op.Seat.give = give
    check("a lying seat's copy does not keep the wallet from sending the request whole", pk is not None and w.credit(pk, 1), getattr(mix, "sent", mix))

def two_heads():

    h = {"account": "11" * 32, "index": 3, "epoch": 5, "beacon": "22" * 32}
    check("a giving up names its head", op.gone_msg(h, b"s" * 32, b"b" * 32) != op.gone_msg(dict(h, index=4), b"s" * 32, b"b" * 32))

def cert_sizes():

    rows = {}
    for nm, q, unit, stake in (("coin", (50, 54, 17, 15), U, 22_000_000), ("banknote", (78, 84, 17, 15), 20 * U, 4_000_000_000)):
        w = World(prof=nm, q=q, seats=120, unit=unit, stake=stake, switch=False)
        w.lab.tick(FROM)
        a = old_pay(w, 0, [(1, unit)])
        b = old_pay(w, 1)
        by_cert(w.p[0], a)
        by_cert(w.p[1], b)
        _, one = w.pay(0, 1, unit // 2)
        _, two = w.pay(1, 0, unit // 2, cert_credit(w, a, 1))
        rows[nm] = {"certificate_bytes": [len(op.cert_rec(w.V, c)) for c in (a, b)], "messages_with_one": one.count(), "messages_with_two": two.count()}
        check(f"real quorums, {nm}: a payment with one certificate, and with two", (one.count(), two.count()) == ((48, 81) if nm == "coin" else (58, 100)), rows[nm])
    return rows

def same_keys():

    w = World(switch=False)
    c = w.w[0].pay([{"payee": w.w[1].account, "amount": U}])
    bd = core.body_digest(c.body)
    check("both forms use the same names for a body, a credit and a decision", c.digest() == bd and
          core.credit_nullifier(c, 0, w.P) == H("credit", bd, 0) and
          core.fold_binding(w.P, c.spent_head(), core.binding_digest(c.body)) == core.binding_digest(c.body) ==
          core.rel_binding(w.P, {"body": c.body}))

if __name__ == "__main__":
    t0 = time.time()
    payments()
    rows = sizes("full" in sys.argv)
    on_off("a copied request, sent on by another seat", "runner_link", copied)
    altered()
    grant_hash()
    head_twice()
    rotten_quorum()
    on_off("one credit used twice", "credit_once", credit_twice)
    on_off("a credit used past its window", "credit_date", credit_old)
    on_off("a credit used by a stranger who knows its opening", "credit_owner", credit_strangers)
    on_off("a credit with one signer too few", "credit_receipt", receipt_short)
    on_off("a made-up answer to a skip query stops a good payment", "skip_owner", skip_lie)
    skip_true()
    abandon()
    change_over()
    burn_in_warm_up()
    last_index()
    second_runner()
    lost_receipt()
    tickets()
    on_off("one signer vouches for two payments of one head", "vouch_once", vouched_twice)
    on_off("a later receipt is lost to a second runner", "stage_rows", stage_rows)
    silent_seats()
    on_off("a packet shown for another order", "order_bound", order_bound)
    shop()
    on_off("a crash while sending sends the goods twice", "ask_delivery", crash)
    same_keys()
    evidence_doors()
    use_evidence()
    bad_proof()
    lost_messages()
    takeovers()
    bad_giver()
    copy_only()
    two_devices()
    slow_device()
    carried_on()
    crash_before_claim()
    lying_copy()
    role_games()
    old_rates()
    on_off("a stranger uses up the allowance of someone's credit", "own_allowance", lock_out)
    on_off("one owner floods a seat with new bodies for one head", "admission", too_many)
    on_off("one good request sent again and again makes a seat check it each time", "repeats", again_and_again)
    on_off("the same through many runners", "repeats_all", many_runners)
    on_off("a runner shows a credit's seat one bad receipt after another", "bad_receipts", bad_receipts)
    looks_at_use()
    on_off("a finished copy sent again and again is checked each time", "copy_again", copies_again)
    on_off("an owner names a key that is no seat's as its runner", "runner_seat", strange_runner)
    old_store()
    for g, nm in (("n_signers", "round 3 with one signer too few"), ("own_statements", "round 3 with a statement left out"),
                  ("round1_answers", "round 2 with a false answer of the credit's seats"), ("predecessor", "a head whose own payment has no good receipt")):
        on_off(nm, g, short_rounds(g))
    wallet_checks()
    on_off("a payment begun with too few signers up ends half signed", "look_first", look_first)
    given_up()
    given_up_often()
    three_signed()
    on_off("a payer gives up a payment so that its next payee can't use the credit", "payee_refused", payee_held_up)
    payee_not_held_up()
    on_off("a runner adds a payment given up that never held the credit", "path_word", path_added)
    all_overlap()
    older_handoff()
    who_gives_up()
    on_off("a payment called given up by two signers: the credit a second time", "free_quorum", false_give_up("free_quorum"))
    on_off("a payment called given up by two signers: the head a second time", "gone_quorum", false_give_up("gone_quorum"))
    on_off("a payment that counted at another head is called given up here: its credit a second time", "free_body", another_heads_payment)
    shown_whole()
    freed_elsewhere()
    signed_and_gave_up()
    cert_head()
    cert_use()
    cert_opening()
    cert_takeover()
    cert_bytes()
    for g, nm in (("cert_signers", "today's certificate with one signature too few"), ("cert_accept", "today's certificate with one acceptance too few"),
                  ("cert_form", "a certificate in today's form for a head of the new form"), ("cert_body", "another payment's certificate")):
        for where in ("head", "credit"):
            if (g, where) != ("cert_form", "credit"):
                on_off(f"{nm}, for a {where}", g, lambda loose, g=g, where=where: cert_lie(g)(loose, where))
    on_off("two payments given up leave too few signers: the third ends half signed", "look_free", signers_used_up)
    on_off("a payment that can't be given up is given up by some", "look_quit", half_given_up)
    look_asked()
    on_off("one owner learns from the look what became of another's payment", "look_fate", fate_of_another)
    own_fate_seen()
    quit_crash()
    on_off("a signer shows a payment given up in another shape: the next one stops", "skip_owner", skip_reshaped)
    on_off("a runner leaves a payment given up out of the next request", "gone_list", list_changed)
    list_bytes()
    ticket_race()
    no_rows()
    verifier_saw_two()
    halves_kept()
    counts_whole()
    today_meets_new()
    on_off("a ticket its owner never signed makes a runner ask the head's seats", "ticket_owner", ticket_flood)
    ticket_size()
    on_off("a stored request with made-up answers stops a takeover", "stored_round1", steering)
    on_off("a crash while a payment in today's form is signed: the wallet signs another", "store_first", stored_first)
    today_with_credit()
    today_expired()
    on_off("a slow device writes an older head over what another goes on from", "ready_late", ready_overtaken)
    on_off("taking a head's receipt again forgets the payments given up", "ready_again", ready_again)
    on_off("a fifth payment given up, that the wallet can't record", "dead_room", fifth_give_up)
    back_after_crash()
    handoff()
    on_off("a request whose giving up would not fit one send", "send_size", send_size)
    on_off("a shop tells who only knows a credit's name its order and amount", "shop_again", shop_again)
    spoiled_copies()
    two_heads()
    more = cert_sizes() if "full" in sys.argv else {}
    out = {"results": RES, "full_size": rows, "with_todays_certificate": more, "all_pass": all(r["pass"] for r in RES), "seconds": round(time.time() - t0, 1)}
    json.dump(out, open(os.path.join(R, "results", "onepass_test.json"), "w"), indent=1)
    print("ALL PASS" if out["all_pass"] else "SOME FAILED", len(RES), "checks in", out["seconds"], "s")
    sys.exit(not out["all_pass"])
