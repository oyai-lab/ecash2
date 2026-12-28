import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from dataclasses import replace
from ecash2 import core, strike
from ecash2.core import (Lab, Params, Refused, Silent, Stall, check_fold, consume_quorum_ok, credit_nullifier, signer_places,
                         sigs_ok, strike_use_slot, strike_wire_slot, verifier_places, wire_nullifier, wire_verifier_places)

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail if not ok else ''}", flush=True)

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

def world(on=True, admit=False, **kw):
    P = Params(n=50, m=54, v=17, u=15, stage1_floor=None, strike=True, strike_verifier=True, strike_vouch=on,
               strike_wire=on, strike_draw=120, strike_need=61, strike_gap=0.0, strike_admit=admit, call_timeout=60.0,
               batch_signatures=os.environ.get("ECASH2_BATCH_SIGS") == "1", **kw)
    lab = Lab(P, seats=300, seed=11)
    clk = Clock()
    book = strike.StrikeBook(P, lab.roster, clock=clk, sleep=clk.sleep)
    a, b = lab.open_account("alice", 5_000_000), lab.open_account("bob", 0)
    return P, lab, book, clk, a, b

def bob_places(P, lab, b):
    return set(signer_places(P, lab.roster, b.head)) | set(verifier_places(P, lab.roster, b.head))

def part_a():
    P, lab, book, clk, a, b = world()
    R = lab.roster
    paid = a.pay([{"payee": b.account, "amount": 20_000}])
    pl = signer_places(P, R, paid.spent_head())
    keep = bob_places(P, lab, b)
    silent = [s for s in pl if s not in keep][-6:]
    lab.set_behavior(silent, "silent")
    f = lab.credit(paid, 0)
    try:
        b.pay([], [f])
        stalled = False
    except Stall as e:
        stalled = str(e)
    check("A: six of 54 consume places silent (four spare): the fold stalls without strikes", bool(stalled), stalled)
    e0 = R.current()
    try:
        c = strike.pay_folds(b, book, [], [f])
        ok, d = sigs_ok(P, R, c) is None and getattr(b, "accept_error", None) is None, getattr(b, "accept_error", None)
    except Exception as x:
        c, ok, d = None, False, repr(x)
    check("A: pay_folds strikes, the replacements approve, Bob's payment is certified and accepted", ok, d)
    if c is None:
        return
    nul = credit_nullifier(paid, 0, P)
    slot = strike_use_slot(nul, b.account)
    struck = sorted(book.struck_nodes.get(slot, ()))
    check("A: two places struck, both silent ones, in place order", struck == sorted(silent[:2]), struck)
    check("A: both burned; epochs opened", all(n in R.tombstoned for n in struck) and R.current() >= e0 + 1,
          f"{e0} -> {R.current()}")
    reps = {n: book.replaced[n] for n in struck}
    held = set(pl) | set(verifier_places(P, R, paid.spent_head()))
    check("A: the replacements hold no place of the credit's head", not (set(reps.values()) & held), reps)
    fold = next(x for x in c.folds if x["kind"] == "credit")
    q = fold["consume"]
    check("A: the quorum names the two replacements", set(reps.values()) <= set(q["signers"]), q["signers"])
    binding = bytes.fromhex(q["consumer_head"])
    check("A: the use slot is recorded paid for Bob's binding", book.paid.get(slot) == binding)
    check("A: consume_quorum_ok holds with them counted", consume_quorum_ok(P, R, paid, nul, q, b.account, binding) is None,
          consume_quorum_ok(P, R, paid, nul, q, b.account, binding))
    Poff = replace(P, strike_vouch=False)
    w = consume_quorum_ok(Poff, R, paid, nul, q, b.account, binding)
    check("A: switch off: the same quorum is refused", w is not None and "outside the pinned" in w, w)
    w = consume_quorum_ok(P, R, paid, nul, q, b.account, b"\x07" * 32)
    check("A: for another binding the replacements count for nothing", w is not None, w)
    n0 = struck[0]
    q2 = dict(q, signers=q["signers"] + [n0])
    w = consume_quorum_ok(P, R, paid, nul, q2, b.account, binding)
    check("A: a quorum naming a place and its replacement is refused", w is not None and "twice" in w, w)
    y0 = reps[n0]
    other_bd = core.H("another binding")
    f2 = b.authorize(b.claimed(lab.credit(paid, 0)), other_bd)
    ok, d = refuses(lambda: lab.net.checkers[y0].consume(f2, b.account, other_bd, for_node=n0), "(R)")
    check("A: R: the replacement refuses another binding of the same credit", ok, d)
    stranger = next(s for s in lab.net.checkers if s not in held and s not in reps.values() and s not in R.tombstoned)
    f1 = b.authorize(b.claimed(lab.credit(paid, 0)), binding)
    ok, d = refuses(lambda: lab.net.checkers[stranger].consume(f1, b.account, binding, for_node=n0), "(R)")
    check("A: a seat that is not the replacement cannot approve for the struck place", ok, d)
    ok, d = refuses(lambda: lab.net.checkers[y0].consume(f1, b.account, binding, for_node=silent[3]), "not struck")
    check("A: a replacement cannot approve for a place not struck in this slot", ok, d)
    ok, d = refuses(lambda: lab.net.checkers[y0].consume(f1, b.account, binding, for_node=stranger), "not a replacement")
    check("A: nor for a seat that holds no consume place", ok, d)
    keepP = lab.net.checkers[y0].P
    lab.net.checkers[y0].P = Poff
    ok, d = refuses(lambda: lab.net.checkers[y0].consume(f1, b.account, binding, for_node=n0), "strike_vouch is off")
    lab.net.checkers[y0].P = keepP
    check("A: switch off at the Checker: no replacement approval", ok, d)

    ok, d = refuses(lambda: book.open_vouch_request(f1, b.account, other_bd, silent[2], pl.index(silent[2])), "")
    check("A: a case for a binding the owner did not authorize is not admitted", ok, d)
    ok, d = refuses(lambda: book.open_vouch_request(f1, b.account, binding, silent[2], pl.index(silent[2]) + 1),
                    "does not hold")
    check("A: a case naming a place the node does not hold is not admitted", ok, d)
    ok, d = refuses(lambda: book.open_vouch_request(f1, "carol", binding, silent[2], pl.index(silent[2])), "")
    check("A: a case for another account is not admitted", ok, d)
    try:
        c2 = b.pay([{"payee": a.account, "amount": 1_000}])
        ok, d = sigs_ok(P, R, c2) is None, "certified"
    except Exception as x:
        ok, d = False, repr(x)
    check("A: Bob's next payment from the new head goes through", ok, d)

def part_b():
    P, lab, book, clk, a, b = world()
    R = lab.roster
    wf = lab.wire(b.account, 500_000)
    ver = wire_verifier_places(P, R, wf["wire"])
    keep = bob_places(P, lab, b)
    silent = [s for s in ver if s not in keep][-4:]
    lab.set_behavior(silent, "silent")
    try:
        b.pay([], [wf])
        stalled = False
    except Stall as e:
        stalled = str(e)
    check("B: four of 17 wire verifier places silent (two spare): the fold stalls without strikes", bool(stalled), stalled)
    e0 = R.current()
    try:
        c = strike.pay_folds(b, book, [], [wf])
        ok, d = sigs_ok(P, R, c) is None and getattr(b, "accept_error", None) is None, getattr(b, "accept_error", None)
    except Exception as x:
        c, ok, d = None, False, repr(x)
    check("B: pay_folds strikes, the replacements approve, Bob's payment is certified and accepted", ok, d)
    if c is None:
        return
    slot = strike_wire_slot(wire_nullifier(wf["wire"]))
    struck = sorted(book.struck_nodes.get(slot, ()))
    check("B: two places struck, both silent ones", struck == sorted(silent[:2]), struck)
    check("B: both burned; epochs opened", all(n in R.tombstoned for n in struck) and R.current() >= e0 + 1)
    reps = {n: book.replaced[n] for n in struck}
    check("B: the replacements hold no verifier place of the wire", not (set(reps.values()) & set(ver)), reps)
    fold = next(x for x in c.folds if x["kind"] == "wire")
    binding = book.paid.get(slot)
    check("B: the wire's slot is recorded paid for Bob's binding", binding is not None and
          {x["seat"] for x in fold["approvals"]} >= set(reps.values()))
    old = c.spent_head()
    why, val, _ = check_fold(P, R, fold, b.account, old, core.binding_digest(c.body), at=c.body["new_head"]["epoch"])
    check("B: check_fold holds with the replacements counted", why is None, why)
    Poff = replace(P, strike_wire=False)
    why, _, _ = check_fold(Poff, R, fold, b.account, old, core.binding_digest(c.body), at=c.body["new_head"]["epoch"])
    check("B: switch off: the same approvals fall short", why is not None and "verifier approvals" in why, why)
    dup = dict(fold, approvals=fold["approvals"] + [dict(a, seat=a["seat"]) for a in fold["approvals"]
                                                    if a["seat"] in reps.values()])
    why, _, _ = check_fold(P, R, dict(dup, approvals=[a for a in dup["approvals"] if a["seat"] not in ver][:4] +
                                      [a for a in dup["approvals"] if a["seat"] in ver][:13]),
                           b.account, old, core.binding_digest(c.body), at=c.body["new_head"]["epoch"])
    check("B: a replacement's approval given twice counts once (13 + 2 places, not 13 + 4)", why is None, why)
    shrunk = [a for a in fold["approvals"] if a["seat"] in ver][:12] + \
        [a for a in fold["approvals"] if a["seat"] in reps.values()] * 2
    why, _, _ = check_fold(P, R, dict(fold, approvals=shrunk), b.account, old, core.binding_digest(c.body),
                           at=c.body["new_head"]["epoch"])
    check("B: 12 places and two replacements twice: 14 of 15, refused", why is not None, why)
    n0 = struck[0]
    y0 = reps[n0]
    other_bd = core.H("another binding")
    f2 = b.authorize(dict(wf), other_bd)
    ok, d = refuses(lambda: lab.net.checkers[y0].approve(f2, b.account, other_bd, for_node=n0), "(R)")
    check("B: R: the replacement refuses another binding of the same wire", ok, d)
    f1 = b.authorize(dict(wf), binding)
    stranger = next(s for s in lab.net.checkers if s not in ver and s not in reps.values() and s not in R.tombstoned)
    ok, d = refuses(lambda: lab.net.checkers[stranger].approve(f1, b.account, binding, for_node=n0), "(R)")
    check("B: a seat that is not the replacement cannot approve for the struck place", ok, d)
    ok, d = refuses(lambda: lab.net.checkers[y0].approve(f1, b.account, binding, for_node=silent[3]), "not struck")
    check("B: a replacement cannot approve for a place not struck in this slot", ok, d)
    keepP = lab.net.checkers[y0].P
    lab.net.checkers[y0].P = Poff
    ok, d = refuses(lambda: lab.net.checkers[y0].approve(f1, b.account, binding, for_node=n0), "strike_wire is off")
    lab.net.checkers[y0].P = keepP
    check("B: switch off at the Checker: no replacement approval", ok, d)
    ok, d = refuses(lambda: book.open_wire_request(f1, b.account, other_bd, silent[2], P.m + ver.index(silent[2])), "")
    check("B: a case for a binding the owner did not authorize is not admitted", ok, d)
    ok, d = refuses(lambda: book.open_wire_request(f1, b.account, binding, silent[2], ver.index(silent[2])), "does not hold")
    check("B: a case naming the place without the verifier tier's number is not admitted", ok, d)
    Pv = replace(P, strike_verifier=False)
    book.P = Pv
    ok, d = refuses(lambda: book.open_wire_request(f1, b.account, binding, silent[2], P.m + ver.index(silent[2])),
                    "strike_verifier is off")
    book.P = P
    check("B: strike_wire needs strike_verifier", ok, d)

def part_c():
    P, lab, book, clk, a, b = world(on=False)
    R = lab.roster
    paid = a.pay([{"payee": b.account, "amount": 20_000}])
    pl = signer_places(P, R, paid.spent_head())
    keep = bob_places(P, lab, b)
    silent = [s for s in pl if s not in keep][-6:]
    lab.set_behavior(silent, "silent")
    ok, d = refuses(lambda: strike.pay_folds(b, book, [], [lab.credit(paid, 0)]), "")
    check("C: switches off: pay_folds strikes nothing; the fold still stalls", ok and not book.struck, d)

    P2, lab2, book2, clk2, a2, b2 = world(admit=True)
    paid2 = a2.pay([{"payee": b2.account, "amount": 20_000}])
    pl2 = signer_places(P2, lab2.roster, paid2.spent_head())
    silent2 = [s for s in pl2 if s not in bob_places(P2, lab2, b2)][-6:]
    lab2.set_behavior(silent2, "silent")
    f = lab2.credit(paid2, 0)
    bd = b2.bind([], [f])
    f1 = b2.authorize(b2.claimed(f), bd)
    ok, d = refuses(lambda: book2.open_vouch_request(f1, b2.account, bd, silent2[0], pl2.index(silent2[0])), "no toll")
    check("C: strike_admit: no case without a toll", ok, d)
    try:
        c = strike.pay_folds(b2, book2, [], [f])
        ok, d = sigs_ok(P2, lab2.roster, c) is None, "certified"
    except Exception as x:
        ok, d = False, repr(x)
    check("C: strike_admit: with tolls, pay_folds completes the payment", ok, d)

def part_d():

    out = {}
    for on in (False, True):
        P, lab, book, clk, a, b = world(on=on)
        paid = a.pay([{"payee": b.account, "amount": 20_000}])
        f = lab.credit(paid, 0)
        bd = b.bind([], [f])
        f = b.approvals(b.claimed(f), bd)
        nul = credit_nullifier(paid, 0, P)
        best = min(_time(lambda: consume_quorum_ok(P, lab.roster, paid, nul, f["consume"], b.account, bd)) for _ in range(5))
        wf = lab.wire(b.account, 1_000)
        bw = b.bind([], [wf])
        wf = b.approvals(wf, bw)
        bw2 = min(_time(lambda: check_fold(P, lab.roster, wf, b.account, b.head, bw)) for _ in range(5))
        out["on" if on else "off"] = (best, bw2)
    d = {k: f"consume_quorum_ok {v[0] * 1e3:.3f} ms, wire check_fold {v[1] * 1e3:.3f} ms" for k, v in out.items()}
    check("D: no strike recorded: the same work off and on (within 15% or 0.05 ms)",
          all(abs(out["on"][i] - out["off"][i]) <= max(0.15 * out["off"][i], 5e-5) for i in (0, 1)), d)
    print("   cost (MEASURED, best of 5 x 50):", d, flush=True)
    return d

def _time(f, k=50):
    t = time.perf_counter()
    for _ in range(k):
        f()
    return (time.perf_counter() - t) / k

def main():
    part_a()
    part_b()
    part_c()
    cost = part_d()
    npass = sum(o["pass"] for o in OUT)
    print(f"{npass} of {len(OUT)} pass, {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "strike_fold_test.json"), "w") as f:
        json.dump({"pass": npass, "of": len(OUT), "seconds": round(time.time() - T0, 1), "cost": cost, "checks": OUT}, f,
                  indent=1)
    sys.exit(0 if npass == len(OUT) else 1)

if __name__ == "__main__":
    main()
