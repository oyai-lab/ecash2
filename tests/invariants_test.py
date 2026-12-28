import copy, json, os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import invariants as inv
from ecash2.core import (DoubleSpendCaught, Lab, Memory, Params, Refused, Silent, Stall, binding_digest, burn, consume_burn,
                         conflict_signers, fold_binding, signer_places, verifier_places)

SMALL = dict(n=10, m=12, v=5, u=4)
RES = []

def case(name, fn):
    t = time.time()
    try:
        ok, why = fn()
    except Exception as e:
        ok, why = False, f"ERROR {type(e).__name__}: {e}"
    RES.append({"case": name, "pass": bool(ok), "detail": why, "seconds": round(time.time() - t, 1)})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {why}", flush=True)

def fires(which, fn):
    try:
        fn()
    except inv.Violation as v:
        return v.inv == which, str(v)
    return False, f"{which} did not fire"

def lab_of(hidden=False, **kw):
    P = Params(**{**SMALL, **kw}, hidden_amounts=hidden, profile="coin")
    lab = Lab(P, seats=60, seed=7, stake=20_000_000_000 if hidden else 22_000_000)
    return P, lab, inv.attach(lab)

def blank(c):

    c.mem = Memory(":memory:")

def honest_run(hidden):
    P, lab, w = lab_of(hidden)
    a, b, c = (lab.open_account(x, f) for x, f in (("alice", 5_000_000), ("bob", 1_000_000), ("carol", 0)))
    for x in (a, b, c):
        w.see(x.last)
    seen = 3
    for i in range(6):
        x, y = ((a, b), (b, c), (c, a))[i % 3] if i >= 3 else (a, (b, c, b)[i])
        cert = x.pay([{"payee": y.account, "amount": 20_000 + i}])
        assert w.see(cert)
        got = y.pay([], [lab.credit(cert, 0)])
        assert w.see(got) and w.see(cert)
        seen += 2
    w.seats()
    if hidden:
        return True, f"{seen} transitions counted, no invariant fired (I5 and I8 rest on the proof)"
    w.ledger()
    return True, f"{seen} transitions counted; {sum(w.bal.values()) + sum(w.live.values()) + w.fees} micro-dollars held = wired in"

def double_spend_caught():

    P, lab, w = lab_of()
    a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    places = signer_places(P, lab.roster, a.head)
    lab.set_behavior(places[:8], "rotten")
    one = a.collect(a.build([{"payee": b.account, "amount": 10_000}], []), avoid=places[8:10], skip_refusers=True)
    two = None
    try:
        two = a.collect(a.build([{"payee": b.account, "amount": 20_000}], []), avoid=places[10:12], skip_refusers=True)
    except (Refused, Stall, DoubleSpendCaught):
        pass
    if two is not None:
        burn(lab.roster, conflict_signers(P, lab.roster, one, two), epoch=0)
    w.seats()
    return True, f"second copy {'certified; only cheaters burned' if two else 'stopped by an honest signer'}; no invariant fired"

def lost_store(which):
    def go():
        P, lab, w = lab_of()
        a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 3_000_000)
        if which == "I1":
            s = lab.net.checkers[signer_places(P, lab.roster, a.head)[0]]
            s.sign(a.sign_owner(a.build([{"payee": b.account, "amount": 10_000}], [])))
            blank(s)
            s.sign(a.sign_owner(a.build([{"payee": b.account, "amount": 20_000}], [])))
        if which == "I4":
            req = a.sign_owner(a.build([{"payee": b.account, "amount": 10_000}], []))
            s = lab.net.checkers[signer_places(P, lab.roster, a.head)[0]]
            s.sign(req)
            blank(s)
            from ecash2.core import abandon_msg, rel_binding
            s.abandon(req.body, a.owner_sign(abandon_msg(rel_binding(P, {"body": req.body}))))
        if which == "I2":
            s = lab.net.checkers[verifier_places(P, lab.roster, a.head)[0]]
            lab.set_behavior(signer_places(P, lab.roster, a.head), "rotten")
            for amount in (10_000, 20_000):
                s.accept(a.collect(a.build([{"payee": b.account, "amount": amount}], [])))
                blank(s)
        if which == "I3":
            c = a.pay([{"payee": b.account, "amount": 10_000}])
            f = b.claimed(lab.credit(c, 0))
            s = lab.net.checkers[signer_places(P, lab.roster, c.spent_head())[0]]
            for amount in (1_000, 2_000):
                bd = b.bind([{"payee": a.account, "amount": amount}], [f])
                s.consume(b.authorize(f, bd), b.account, bd)
                blank(s)
    return lambda: fires(which, go)

def restart(path):

    def go():
        P, lab, w = lab_of()
        a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
        s = lab.net.checkers[signer_places(P, lab.roster, a.head)[0]]
        for k, f in s.guard.inner.items():
            setattr(s, k, f)
        inv.SeatGuard(s, path)
        s.sign(a.sign_owner(a.build([{"payee": b.account, "amount": 10_000}], [])))
        for k, f in s.guard.inner.items():
            setattr(s, k, f)
        blank(s)
        inv.SeatGuard(s, path)
        s.sign(a.sign_owner(a.build([{"payee": b.account, "amount": 20_000}], [])))
    return go

def restart_both():
    with tempfile.TemporaryDirectory() as t:
        kept, why = fires("I1", restart(os.path.join(t, "guard.db")))
    lost, _ = fires("I1", restart(None))
    return kept and not lost, f"with a file: {why}; without one it does not fire, as stated"

def lawful_move():

    P, lab, w = lab_of()
    a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 2_000_000)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    cr = b.claimed(lab.credit(c, 0))
    b0 = b.build([{"payee": a.account, "amount": 10_000}], [cr]).body
    b.approvals(cr, fold_binding(P, b.head, binding_digest(b0)))
    rel = b.abandon(b0)
    b1 = b.pay([{"payee": a.account, "amount": 20_000}])
    b.pay([], [dict(cr, releases=[rel], spent_by=b1)])
    if getattr(b, "accept_error", None):
        return False, f"the lawful move was stopped: {b.accept_error}"
    g = lab.net.checkers[signer_places(P, lab.roster, c.spent_head())[0]].guard
    key = ("signer", inv.credit_nullifier(c, 0, P))
    ok, why = fires("I3", lambda: g._move(key, ("x", b"y"), lambda held: False))
    return ok, f"a lawful release passed; {why}"

def stays_stopped():
    P, lab, w = lab_of()
    a = lab.open_account("alice", 5_000_000)
    w.see(a.last)
    w.bal[a.account] += 1
    b = lab.open_account("bob", 1_000_000)
    for _ in range(2):
        ok, why = fires("I8", lambda: w.see(b.last))
        if not ok:
            return False, why
    return True, "a second look at the same payment is refused as well"

def past_threshold():

    P, lab, w = lab_of()
    a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    w.see(a.last)
    lab.set_behavior(list(lab.net.checkers), "rotten")

    def go():
        for amount in (10_000, 20_000):
            c = a.collect(a.build([{"payee": b.account, "amount": amount}], []))
            a.acceptance(c)
            w.see(c)
    return fires("I6", go)

def credit_twice():

    P, lab, w = lab_of()
    a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 1_000_000)
    w.see(a.last), w.see(b.last)
    c = a.pay([{"payee": b.account, "amount": 10_000}])
    w.see(c)
    lab.set_behavior(list(lab.net.checkers), "rotten")

    def go():
        for _ in range(2):
            got = b.pay([], [lab.credit(c, 0)])
            if not w.see(got):
                raise RuntimeError(f"setup: the fold does not count ({getattr(b, 'accept_error', None)})")
    return fires("I7", go)

def no_epoch_no_burn():
    P, lab, w = lab_of()
    a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    c = a.pay([{"payee": b.account, "amount": 10_000}])
    c = copy.deepcopy(c)
    c.body["old_head"]["epoch"] = lab.roster.current() + 1
    r = consume_burn(P, lab.roster, lab.net, c, 0, {"consumer_head": ""}, {"consumer_head": ""})
    try:
        burn(lab.roster, [next(iter(lab.net.checkers))], epoch=lab.roster.current() + 1)
        return False, "burn took an epoch that does not exist"
    except Refused as e:
        return r["burned"] == 0 and not lab.roster.tombstoned, e.why

def ledger_tampered(which):
    def go():
        P, lab, w = lab_of()
        a = lab.open_account("alice", 5_000_000)
        w.see(a.last)
        if which == "I8":
            w.bal[a.account] += 1
            w.ledger()
        if which == "I5":
            body = copy.deepcopy(a.last.body)
            body["new_head"]["balance"] += 1
            if not inv.conserves(body, [f["wire"]["amount"] for f in a.last.folds]):
                raise inv.Violation("I5", "a balance one micro-dollar too high is seen")
        if which == "I9":
            burn(lab.roster, [next(iter(lab.net.checkers))])
            w.seats()
    return lambda: fires(which, go)

case("honest run, open amounts: nothing fires", lambda: honest_run(False))
case("honest run, hidden amounts: nothing fires", lambda: honest_run(True))
case("a double spend attempt with 8 of 12 signers rotten: no honest seat named", double_spend_caught)
case("I0: quorums that do not overlap are refused", lambda: fires("I0", lambda: inv.check_params(Params(n=6, m=12, v=5, u=4))))
for k, what in (("I1", "a signer's store is lost and it would sign a second body"),
                ("I2", "a verifier's store is lost and it would accept a second transition"),
                ("I3", "a credit signer's store is lost and it would let the credit be used twice"),
                ("I4", "a signer's store is lost and it would abandon what it signed")):
    case(f"{k}: {what}", lost_store(k))
case("I0: a safeguard the proofs assume is off", lambda: fires("I0", lambda: inv.check_params(Params(**SMALL).off("nullifier"))))
case("I1 after a restart: the guard's own file", restart_both)
case("I3 along a release: lawful passes, unlawful stops", lawful_move)
case("after a violation the watch stays stopped", stays_stopped)
case("I6: past the threshold, two transitions of one head count", past_threshold)
case("I7: past the threshold, one credit is used by two transitions that count", credit_twice)
case("S33: evidence that names no epoch burns nobody", no_epoch_no_burn)
for k, what in (("I5", "figures that do not add up"), ("I8", "a ledger one micro-dollar off"), ("I9", "an honest seat burned")):
    case(f"{k}: {what}", ledger_tampered(k))
good = all(r["pass"] for r in RES)
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "invariants_test.json")
json.dump({"params": SMALL, "all_pass": good, "cases": RES}, open(p, "w"), indent=1)
print("ALL PASS" if good else "SOME FAILED")
sys.exit(not good)
