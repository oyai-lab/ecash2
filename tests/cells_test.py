import json, os, sys, threading, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2 import core, cells as cl
from ecash2 import ring as ringmod
from ecash2.core import Params, Roster, Lab, Refused, wire_msg

OUT, T0 = [], time.time()
SMALL = dict(n=5, m=7, v=5, u=4)

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def refused(name, fn, want=""):
    try:
        fn()
        check(name, False, "not refused")
    except Refused as x:
        check(name, want in x.why, x.why)

def synthetic(N, epochs=1):

    R = Roster()
    seats = {f"s{i:06d}": os.urandom(32).hex() for i in range(N)}
    for s in seats:
        R.stake[s] = 1
    for _ in range(epochs):
        R.epochs.append(dict(seats)); R.bls.append({}); R.epoch_stake.append({s: 1 for s in seats})
    return R, seats

def grow(R, n=1):
    for _ in range(n):
        R.epochs.append(dict(R.epochs[-1])); R.bls.append({}); R.epoch_stake.append(dict(R.epoch_stake[-1]))

def part1():
    for N, f, odds in ((3000, 0.25, 1e-9), (300, 0.05, 1e-6), (60, 0.05, 1e-3)):
        k = cl.safety_floor(N, f, odds)
        F = int(f * N)
        above = all(cl.break_odds(N, F, x) <= odds for x in range(k, min(N, k + 90) + 1))
        below = any(cl.break_odds(N, F, x) > odds for x in range(k - 1, k))
        check(f"floor N={N}, {f:.0%} rotten, odds {odds:g}: k={k}; every size from k to k+90 is under the odds; "
              f"k-1 is not", above and below, f"break odds at k: {cl.break_odds(N, F, k):.3g} (DERIVED, exact)")
    check("no floor at a third rotten or more (only the whole roster is safe)",
          cl.safety_floor(3000, 1 / 3, 1e-9) is None and cl.safety_floor(3000, 0.4, 1e-3) is None)
    rows = [cl.sizing(N, f, o) for N in (3000, 30_000, 300_000) for f in (0.2, 0.25) for o in (1e-9, 1e-12)]
    for r in rows:
        print("   sizing (MODELED):", r)
    OUT.append({"sizing": rows})
    check("sizes for the rerun recorded (results/cells_test.json, 'sizing')", all(r["k"] for r in rows))

def part2():
    R, seats = synthetic(600)
    cp = cl.CellParams(rotten=0.05, fail_odds=1e-6, redraw_every=4, replace_per_epoch=2, min_cells=5)
    C = cl.Cells(R, cp).attach()
    k = C.layout(0)["k"]
    n = C.layout(0)["coin"]
    names = [f"acct-{i}" for i in range(5000)]
    cnt = [0] * n
    for a in names:
        cnt[C.cell_of(a, 0)[1]] += 1
    mean = len(names) / n
    check(f"partition: {n} coin cells of committee size {k}; 5,000 accounts spread evenly",
          n == 5 and all(abs(c - mean) < 0.15 * mean for c in cnt), f"per cell {cnt} (MEASURED)")
    C2 = cl.Cells(R, cp)
    C2.beacons = C.beacons
    same = all(C.cell_of(a, 0) == C2.cell_of(a, 0) for a in names[:500]) and \
        C.committees("coin", 0) == C2.committees("coin", 0)
    check("the same roster and beacons give every checker the same cells and committees", same)
    grow(R, 3)
    stable = all(C.cell_of(a, 0) == C.cell_of(a, 3) for a in names[:1000])
    grow(R, 1)
    moved = sum(C.cell_of(a, 3) != C.cell_of(a, 4) for a in names) / len(names)
    check("stable within a period; redrawn at the next (period of 4 epochs)", stable and 0.6 < moved < 0.95,
          f"{moved:.1%} of accounts change cell at the redraw (expected about {1 - 1 / n:.0%})")
    C.set_kind("wire-acct", "wire")
    fam, idx = C.cell_of("wire-acct", 4)
    check("wire accounts sit in separate cells, drawn apart from the coin cells",
          fam == "wire" and C.committees("wire", 4)[0] != C.committees("coin", 4)[0])
    refused("an account's family is fixed at opening", lambda: C.set_kind("wire-acct", "coin"), "fixed")

def part3():
    R, seats = synthetic(600)
    cp = cl.CellParams(rotten=0.05, fail_odds=1e-6, redraw_every=6, replace_per_epoch=2, min_cells=4)
    C = cl.Cells(R, cp).attach()
    grow(R, 5)
    k = C.layout(0)["k"]
    ok_disjoint = ok_size = ok_repl = True
    for e in range(6):
        cs, sp = C.committees("coin", e)
        flat = [s for c in cs for s in c]
        ok_disjoint &= len(flat) == len(set(flat)) and not set(flat) & set(sp)
        ok_size &= all(len(c) == k for c in cs) and k >= C.floor(e)
        if e:
            prev = C.committees("coin", e - 1)[0]
            ok_repl &= all(len(set(a) - set(b)) == cp.replace_per_epoch for a, b in zip(prev, cs))
    check(f"committees disjoint, each of size {k} (the floor), 2 of each replaced every epoch", ok_disjoint and ok_size
          and ok_repl)

    C2 = cl.Cells(R, cp)
    C2.beacons = dict(C.beacons)
    C2.beacons[0] = os.urandom(32)
    a = C.committees("coin", 1)[0]
    b = C2.committees("coin", 1)[0]
    check("which members leave is a pseudo-random function of the previous epoch's root",
          C.committees("coin", 0)[0] != C2.committees("coin", 0)[0] or a != b)

    gone = C.committees("coin", 5)[0][0][0]
    R.epochs.append({s: v for s, v in R.epochs[-1].items() if s != gone}); R.bls.append({})
    R.epoch_stake.append({s: 1 for s in R.epochs[-1]})
    cs6 = C.committees("coin", 6)[0] if C.period(6) != C.period(5) else C.committees("coin", 6)[0]
    check("a seat removed from the roster sits on no committee after", all(gone not in c for c in cs6) and
          all(len(c) == k for c in cs6))

    R, seats = synthetic(3000)
    rot = set(list(seats)[:750])
    cp = cl.CellParams(rotten=0.25, fail_odds=1e-9, redraw_every=10, replace_per_epoch=5, min_cells=3)
    C = cl.Cells(R, cp).attach()
    worst = 0.0
    for e in range(60):
        if e:
            grow(R)
        for fam in cl.FAMILIES:
            for c in C.committees(fam, e)[0]:
                worst = max(worst, len(rot & set(c)) / len(c))
        r = C.ring_committee(e)
        worst = max(worst, len(rot & set(r)) / len(r))
    check(f"3,000 seats, 750 rotten, committees of {C.layout(0)['k']}: no committee reached a third rotten in 60 "
          f"epochs (coin, wire, ring)", worst < 1 / 3, f"worst share rotten {worst:.3f} (MEASURED)")

def part4():
    R, seats = synthetic(600)
    cp = cl.CellParams(rotten=0.05, fail_odds=1e-6, redraw_every=2, ops_per_cell=100, min_cells=1)
    C = cl.Cells(R, cp).attach()
    k = C.layout(0)["k"]
    counts = [C.layout(0)["coin"]]
    for load in (350, 100_000, 0):
        for led in list(C.ledgers.values()):
            if led.name.startswith("coin"):
                led.ops = 0
        first = next(l for (f, _), l in C.ledgers.items() if f == "coin")
        first.ops = load
        p = C.period(R.current())
        grow(R, 2)
        R.epoch_hooks[-1](R.current())
        counts.append(C.layout(p + 1)["coin"])
    check(f"cells follow the load: 1, then 4 for 350 records, then capped at {600 // k} by the floor, then back to 1",
          counts == [1, 4, 600 // k, 1], f"cells per period {counts}; committee size {k}")

def part5():
    P = Params(**SMALL)
    L = Lab(P, seats=40, seed=5, stake=50_000_000)
    C = cl.Cells(L.roster, cl.CellParams(rotten=0.05, fail_odds=1e-3, redraw_every=4, min_cells=2)).attach()
    e = L.roster.current()
    nc = C.node_committee(e)
    check("the node committee is, by default, every seat of the epoch (the roster consensus)", nc == C.seats(e))
    new = SigningKey.generate()
    from ecash2 import bls
    bsk, bpk, bpop = None, None, None
    ch = [["admit", "n00001", bytes(new.verify_key).hex(), 70_000_000], ["remove", "s00003"], ["stake", "s00004", 1]]
    msg = cl.change_msg(e, ch)
    q = {c.seat: c.sk.sign(msg).signature.hex() for c in L.checkers}
    keys = {c.seat: (c.bpk, c.bpop) for c in L.checkers}
    few = dict(list(q.items())[:24])
    refused("node changes signed by 60% of the stake are refused", lambda: cl.apply_changes(C, ch, few, keys),
            "two thirds")
    e2 = cl.apply_changes(C, ch, q, keys, require_pop=False)
    ok = "n00001" in L.roster.epochs[e2] and "s00003" not in L.roster.epochs[e2] and L.roster.stake["s00004"] == 1
    check("the node committee admits, removes and restakes, and makes the next epoch", ok, f"epoch {e2}")
    refused("a change not signed for this epoch is refused (no replay)", lambda: cl.apply_changes(C, ch, q, keys),
            "two thirds")
    r0, r1 = C.ring_committee(e2), C.ring_committee(e2 + 0)
    L.tick()
    r2 = C.ring_committee(L.roster.current())
    check("one ring committee, at the committee size, rotated each epoch", len(r0) == C.layout(C.period(e2))["k"]
          and r0 == r1 and (len(set(r0) - set(r2)) == C.cp.replace_per_epoch or C.period(e2) != C.period(e2 + 1)))

    P.ring_settle = True
    save = (ringmod.check_ring, core.ring_cert_ok, ringmod.ring_digest)
    try:
        ringmod.check_ring = lambda *a, **k: None
        core.ring_cert_ok = lambda *a, **k: None
        wire = {"account": "x", "index": 1, "outputs": [], "deadline": 9}
        ring1 = {"wires": [wire], "links": [((0, 0), 0, 0)]}
        ringmod.ring_digest = lambda ring, bodies: core.H("t", str(ring))
        took = threading.Event()

        def hold_roster():
            with L.roster.lock:
                took.set(); time.sleep(0.5)
        t = threading.Thread(target=hold_roster); t.start(); took.wait()
        t0 = time.time()
        why1 = L.roster.record_ring(P, ring1, [], [], [])
        waited = time.time() - t0
        t.join()
        ring2 = dict(ring1, other=1)
        why2 = L.roster.record_ring(P, ring2, [], [], [])
        name = ringmod.ring_nul(ringmod.wire_id(wire), 0)
        check("ring credits are recorded by the ring committee, in its own ledger, not under the roster's lock",
              why1 is None and name in C.ring_ledger.consumed and waited < 0.3, f"waited {waited * 1000:.0f} ms")
        check("a ring credit taken by one ring is refused to a second", why2 and "already consumed" in why2, why2)
    finally:
        ringmod.check_ring, core.ring_cert_ok, ringmod.ring_digest = save
    L.tick()
    rec = C.epoch_record.get(L.roster.current() - 1)
    check("the node committee seals every cell's root and the ring's into the epoch record", bool(rec), rec)

def part6():
    P = Params(**SMALL)
    L = Lab(P, seats=60, seed=11, stake=200_000_000)
    C = cl.Cells(L.roster, cl.CellParams(rotten=0.05, fail_odds=1e-3, redraw_every=3, replace_per_epoch=2,
                                         min_cells=3)).attach()
    k = C.layout(0)["k"]
    a = L.open_account("alice", 5_000_000)
    b = L.open_account("bob", 1_000_000)
    la, lb = C.ledger_of(a.account), C.ledger_of(b.account)
    check(f"accounts open in their own cells ({C.layout(0)['coin']} coin cells of {k})",
          la.accounts.get(a.account, {}).get("beacon") and lb.accounts.get(b.account, {}).get("beacon"),
          f"alice in {la.name}, bob in {lb.name}")
    w = L.wire(a.account, 2_000_000)
    cert = a.pay([], [w])
    nul = cert.body["folds"][0]["nul"]
    check("a wire in is recorded by the payee's cell committee, in that cell's ledger",
          nul in C.ledger_of(a.account).consumed)

    e = L.roster.current()
    fam, idx = C.cell_of(a.account, e)
    mem = set(C.committee(fam, idx, e))
    w2 = dict(L.wire(a.account, 1_000_000)["wire"])
    w2["ext_id"] += "-x"
    outside = {c.seat: c.sk.sign(wire_msg(w2)).signature.hex() for c in L.checkers if c.seat not in mem}
    inside = {c.seat: c.sk.sign(wire_msg(w2)).signature.hex() for c in L.checkers if c.seat in mem}
    roster_ok = 3 * len(outside) > 2 * len(L.checkers)
    why_out = core.consortium_check(L.roster, w2, outside)
    why_in = core.consortium_check(L.roster, w2, inside)
    check("with cells on, two thirds of the roster without the cell's committee cannot record a wire",
          roster_ok and why_out and "committee" in why_out, why_out)
    check("the cell's committee alone records it", why_in is None)
    roster = C.roster
    roster.cells = None
    plain = core.consortium_check(L.roster, w2, outside)
    roster.cells = C
    check("control: without cells the same roster quorum records it", plain is None)

    while C.period(L.roster.current()) == C.period(e):
        L.tick()
    led2 = C.ledger_of(a.account)
    check("after the redraw the account's records sit in its new cell", nul in led2.consumed and led2.name != la.name,
          f"{la.name} -> {led2.name}")

    try:
        b2 = b.pay([{"payee": a.account, "amount": 1000}])
        c2 = a.pay([], [L.credit(b2, 0)])
        check("payments go on across the redraw", c2 is not None)
    except Exception as x:
        check("payments go on across the redraw", False, repr(x))

    L.roster.wire_consumed.pop(nul, None)
    save = core.fold_binding
    try:
        core.fold_binding = lambda *x: core.H("another transition")
        why = L.roster.record_wires(P, cert)
    finally:
        core.fold_binding = save
        L.roster.wire_consumed[nul] = led2.consumed[nul]
    check("a wire recorded before the redraw cannot be taken again after it: the new cell refuses",
          why is not None and "already consumed" in why, why)
    check("control: the same transition again, same binding, is accepted (recording is idempotent)",
          L.roster.record_wires(P, cert) is None)

    other = next(x for x in (f"z{i}" for i in range(1000)) if C.ledger_of(x) is not led2)
    def cross():
        with C.hold([a.account, other]):
            pass
    refused("a record naming accounts of two cells is refused", cross, "cross cells")

    first = C.ledger_of(a.account)
    third = C.ledger_of(other)
    blocked = []
    with first.lock:
        def other_cell():
            t0 = time.time()
            with C.hold([other]):
                blocked.append(time.time() - t0)
        t = threading.Thread(target=other_cell); t.start(); t.join(2)
    check("one cell's lock does not stop another cell (multi-consensus)", blocked and blocked[0] < 0.1,
          f"{blocked[0] * 1000:.2f} ms" if blocked else "blocked")

def part7():
    P = Params(**SMALL)
    calls = {"n": 0}
    labs = {}
    for on in (False, True):
        L = Lab(P, seats=60, seed=13, stake=200_000_000)
        C = None
        if on:
            C = cl.Cells(L.roster, cl.CellParams(rotten=0.05, fail_odds=1e-3, redraw_every=50, min_cells=3)).attach()
        a = L.open_account("alice", 50_000_000)
        b = L.open_account("bob", 1_000_000)
        if on:
            for nm in ("wire_check", "hold", "ledger_of", "cell_of", "committees", "layout", "quorum_check"):
                f = getattr(C, nm)
                setattr(C, nm, (lambda f: lambda *x, **y: (calls.__setitem__("n", calls["n"] + 1), f(*x, **y))[1])(f))
        labs[on] = (L, a, b, [])
    for i in range(10):
        for on in ((False, True) if i % 2 == 0 else (True, False)):
            L, a, b, ts = labs[on]
            t0 = time.time()
            c = a.pay([{"payee": b.account, "amount": 10_000}])
            b.pay([], [L.credit(c, 0)])
            ts.append(time.time() - t0)
    check("a coin payment and its fold never consult the cells (10 payments, 10 folds)", calls["n"] == 0,
          f"{calls['n']} calls")
    med = {on: sorted(labs[on][3])[5] for on in labs}
    mean = {on: sum(labs[on][3]) / 10 for on in labs}
    check("payment time with cells on is not above cells off beyond noise (median of 10, pay and fold)",
          med[True] <= med[False] * 1.25 + 0.05,
          f"median on {med[True] * 1000:.0f} ms, off {med[False] * 1000:.0f} ms; mean on {mean[True] * 1000:.0f}, "
          f"off {mean[False] * 1000:.0f} ms (MEASURED, this container; the cells are not called, so any gap is noise)")

    L = Lab(P, seats=60, seed=17, stake=200_000_000)
    C = cl.Cells(L.roster, cl.CellParams(rotten=0.05, fail_odds=1e-3, min_cells=3)).attach()
    w = L.wire("acct-q", 1_000_000)
    C.checks["sig_verifies"] = 0
    t0 = time.time()
    for _ in range(20):
        core.consortium_check(L.roster, w["wire"], w["quorum"])
    t_on = (time.time() - t0) / 20
    n_on = C.checks["sig_verifies"] / 20
    L.roster.cells = None
    t0 = time.time()
    for _ in range(20):
        core.consortium_check(L.roster, w["wire"], w["quorum"])
    t_off = (time.time() - t0) / 20
    check("checking a wire verifies the committee's signatures only, and takes less time",
          n_on == C.layout(0)["k"] and t_on < t_off,
          f"{n_on:.0f} of {len(w['quorum'])} signatures; {t_on * 1000:.2f} ms vs {t_off * 1000:.2f} ms (MEASURED)")

def sign_by(L, seats, msg):
    return {s: L.net.checkers[s].sk.sign(msg).signature.hex() for s in seats}

def open_as(L, C, name, funds, kind):

    P = L.P
    w = core.Wallet(P, L.roster, L.net, name)
    C.set_kind(w.account, kind)
    rate = core.USD_RATE
    wire = L.wire(w.account, funds + core.units_up(P.open_fee, rate) + core.units_up(P.min_fee, rate))
    w.head = core.genesis_head(w.account, L.roster.current(), L.roster.issue_beacon(P, w.account, wire), P.hidden_amounts)
    w.pay([], [wire], fee=core.fee_for(P, [], rate))
    return w

def part8():
    P = Params(**SMALL)
    L = Lab(P, seats=60, seed=19, stake=200_000_000)
    C = cl.Cells(L.roster, cl.CellParams(rotten=0.05, fail_odds=1e-3, redraw_every=3, min_cells=3)).attach()
    a = L.open_account("alice", 5_000_000)
    cert = a.pay([{"payee": cl.EXIT, "amount": 1_000_000}])
    e = L.roster.current()
    fam, idx = C.cell_of(a.account, e)
    mem = C.committee(fam, idx, e)
    rec = {"kind": "out", "account": a.account, "cert": cert.digest().hex(), "out": 0, "amount": 1_000_000,
           "rail": "ACH", "dest": "bank-123", "epoch": e}
    q = sign_by(L, mem, cl.out_msg(rec))
    outside = sign_by(L, [c.seat for c in L.checkers if c.seat not in mem], cl.out_msg(rec))
    why = C.record_out(P, cert, 0, "ACH", "bank-123", outside)
    check("money out: two thirds of the roster without the cell's committee cannot record it", why and "committee" in
          why, why)
    check("money out: the paying account's cell committee records it, in that cell's ledger",
          C.record_out(P, cert, 0, "ACH", "bank-123", q) is None and
          any(r["dest"] == "bank-123" for r in C.ledger_of(a.account).accounts[a.account]["outs"].values()))
    check("money out: the same record again is accepted (idempotent)", C.record_out(P, cert, 0, "ACH", "bank-123", q)
          is None)
    q2 = sign_by(L, mem, cl.out_msg(dict(rec, dest="bank-999")))
    why = C.record_out(P, cert, 0, "ACH", "bank-999", q2)
    check("money out: the same output to another destination is refused", why and "already left" in why, why)
    c2 = a.pay([{"payee": "someone", "amount": 1000}])
    why = C.record_out(P, c2, 0, "ACH", "bank-123", q)
    check("money out: an output not addressed to the exit is refused", why and "exit" in why, why)
    forged = core.cert_copy(P, cert)
    forged.body = dict(forged.body, outputs=[dict(forged.body["outputs"][0], amount=9_000_000)] +
                       forged.body["outputs"][1:])
    why = C.record_out(P, forged, 0, "ACH", "bank-123", q)
    check("money out: an uncertified payment is refused", why and "not a certified" in why, why)
    while C.period(L.roster.current()) == C.period(e):
        L.tick()
    why = C.record_out(P, cert, 0, "ACH", "bank-999", q2)
    check("money out: after a redraw the new cell still refuses the output under another record",
          why and "already left" in why, why)

    wa = open_as(L, C, "wiry", 5_000_000, "wire")
    wc = wa.pay([{"payee": a.account, "amount": 2_000_000}])
    e = L.roster.current()
    fam, idx = C.cell_of(wa.account, e)
    mem = C.committee(fam, idx, e)
    slot = wc.body["old_head"]["index"]
    msg = cl.settle_msg(wa.account, slot, wc.digest().hex())
    check("a wire account opens in a wire cell, decided by its committee", fam == "wire" and
          C.ledger_of(wa.account).accounts[wa.account]["beacon"])
    why = C.settle_wire(P, wc, sign_by(L, [c.seat for c in L.checkers if c.seat not in mem], msg))
    check("a wire is not settled without its wire cell's committee", why and "committee" in why, why)
    check("a wire is settled by its wire cell's committee", C.settle_wire(P, wc, sign_by(L, mem, msg)) is None)
    led = C.ledger_of(wa.account)
    name = core.H("cell-settle", wa.account, slot).hex()
    led.consumed[name] = "another payment"
    led.accounts[wa.account]["settled"][name] = "another payment"
    why = C.settle_wire(P, wc, sign_by(L, mem, msg))
    check("a second payment for a settled slot is refused", why and "already settled" in why, why)
    check("a coin account's payment is not a wire to settle", C.settle_wire(P, c2, {}) == "not a wire account")

if __name__ == "__main__":
    for part in (part1, part2, part3, part4, part5, part6, part7, part8):
        part()
    fails = [o for o in OUT if "check" in o and not o["pass"]]
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "cells_test.json"), "w") as f:
        json.dump({"checks": OUT, "seconds": round(time.time() - T0, 1)}, f, indent=1)
    n = sum(1 for o in OUT if "check" in o)
    print(f"\ncells_test: {n - len(fails)} of {n} pass, {time.time() - T0:.1f} s")
    sys.exit(1 if fails else 0)
