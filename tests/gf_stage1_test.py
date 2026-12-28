import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import H, Lab, Params, Refused, gf_msg
from ecash2 import gf_stage1 as s1
from ecash2 import guyfawkes as gf

SMALL = dict(n=5, m=7, v=5, u=4)
RESULTS = []
D_OFF, B = 0.200, 0.020

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def main():
    t0 = time.time()
    P = Params(**SMALL, hidden_amounts=True, profile="banknote")

    lab = Lab(P, seats=40, seed=11, stake=20_000_000_000)
    g = s1.GFNet(lab, D_off=D_OFF, B=B)
    payees = lab.open_account("payee", 0)
    rows = {}

    def fresh(name):
        return lab.open_account(name, 600_000_000)

    def reset():
        g.behavior.clear()
        g.commit_delay_extra.clear()
        for v in g.views.values():
            v.offset, v.trusted = 0.0, True

    def upper(w, **kw):
        return s1.pay(lab, g, w, [{"payee": payees.account, "amount": 200_000_000}], **kw)

    reset()
    w = fresh("a1")
    cert, r = upper(w)
    rows["honest_upper"] = r
    check("upper-band banknote: stage one applies", r["applies"] and cert.body["band"] == [100_000_000, 1_000_000_000])
    check("honest upper-band banknote accepted with both signatures",
          r["accepted"] and r["confirmed"] == P.v and s1.acceptance_ok(P, lab.roster, g, cert) is None,
          f"confirmed {r['confirmed']} of {P.v}; gap {r['gap_s']*1000:.0f} ms; wait {r['wait_s']*1000:.0f} ms")
    check("no added wait when the acceptance request comes after D + reveal delay", r["wait_s"] == 0.0,
          f"signing round {r['round_s']*1000:.0f} ms wall (MEASURED, one-process lab)")

    reset()
    w = fresh("a2")
    cert2, r2 = s1.pay(lab, g, w, [{"payee": payees.account, "amount": 35_000_000}])
    check("lower-band banknote ($35): stage one does not apply, accepted as today",
          not r2["applies"] and cert2.accept and len(cert2.accept) >= P.u)

    from ecash2.core import verifier_places
    for label, setup in (
            ("gives no Guy Fawkes commitment", lambda w: g.behavior.update({lab.places(w)[0]: "no_commit"})),
            ("names a step far outside its chain (S4)", lambda w: g.behavior.update({lab.places(w)[0]: "wild_step"})),
            ("reveals a key that does not chain", lambda w: g.behavior.update({lab.places(w)[0]: "bad_reveal"})),
            ("has its commitment arrive after D - B", lambda w: g.commit_delay_extra.update(
                {(lab.places(w)[0], v): D_OFF for v in verifier_places(P, lab.roster, w.head)}))):
        reset()
        w = fresh("a3_" + label.split()[0])
        setup(w)
        c, r = upper(w)
        rows["one_bad_" + label.split()[0]] = r
        check(f"1 signer {label} -> accepted on the spare signers (F1 fixed)",
              r["accepted"] and s1.acceptance_ok(P, lab.roster, g, c) is None,
              f"{r.get('signers')} signed; {r.get('both_min')} pass both at the weakest verifier; {r.get('why', '')}")
    reset()
    w = fresh("a3_three")
    for s in lab.places(w)[:3]:
        g.behavior[s] = "bad_reveal"
    c, r = upper(w)
    check("3 signers reveal bad keys (more than m - n = 2) -> refused, nothing accepted",
          not r["accepted"] and c.accept is None, r.get("why", ""))

    def slow_spares(w, secs, seats=None):
        undo = []
        for s in (lab.places(w)[-2:] if seats is None else seats):
            c = lab.net.checkers[s]
            real = c.sign

            def late(req, real=real):
                time.sleep(secs)
                return real(req)
            c.sign = late
            undo.append(c)
        return undo

    for label, bad, want_ok in (("no bad leg", 0, True), ("one bad leg", 1, True), ("two bad legs", 2, True)):
        reset()
        w = fresh("g1_" + str(bad))
        pl = lab.places(w)
        for s in pl[:bad]:
            g.behavior[s] = "bad_reveal"
        slowed = slow_spares(w, 3.0)
        c, r = upper(w)
        for x in slowed:
            del x.sign
        rows["g1_bad_" + str(bad)] = r
        check(f"no grace, {label}, spares 3 s slower -> accepted using {bad} spares, round does not wait for them",
              r["accepted"] == want_ok and r["spares_used"] == bad and r["signers"] == P.n + bad
              and r["round_s"] < 3.0 and (r["spare_wait_s"] == 0.0) == (bad == 0)
              and s1.acceptance_ok(P, lab.roster, g, c) is None,
              f"round {r['round_s']*1000:.0f} ms; spare wait {r['spare_wait_s']*1000:.0f} ms")
    reset()
    w = fresh("g1_dead")
    g.behavior[lab.places(w)[0]] = "bad_reveal"
    for s in lab.places(w)[-2:]:
        lab.net.checkers[s].behavior = "silent"
    sp = lab.places(w)[-2:]
    c, r = upper(w)
    for s in sp:
        lab.net.checkers[s].behavior = "honest"
    check("no grace, one bad leg, both spares silent -> refused, nothing accepted",
          not r["accepted"] and c.accept is None and r["spares_used"] == 0, r.get("why", ""))

    meas = {}
    for ask_all in (True, False):
        P.stage1_ask_all = ask_all
        signed, secs, locked = [], [], []
        for k in range(3):
            reset()
            w = fresh(f"m_{ask_all}_{k}")
            pl = lab.places(w)
            before = {s: len(lab.net.checkers[s].open) for s in pl}
            c, r = upper(w)
            signed.append(r["signers"])
            secs.append(r["round_s"])
            t_end = time.time() + 10
            want = P.m if ask_all else P.n
            while time.time() < t_end and sum(len(lab.net.checkers[s].open) > before[s] for s in pl) < want:
                time.sleep(0.05)
            locked.append(sum(len(lab.net.checkers[s].open) > before[s] for s in pl))
        meas["ask_all" if ask_all else "ask_n"] = {"signers": signed, "stake_locked_at": locked, "round_s": [round(x, 3) for x in secs]}
    P.stage1_ask_all = True
    rows["f1_cost"] = meas
    check("F1 (b) cost measured: asking all m, every place signs (stake locked at m seats, not n)",
          all(x == P.m for x in meas["ask_all"]["stake_locked_at"]) and all(P.n <= x <= P.m for x in meas["ask_all"]["signers"])
          and all(x == P.n for x in meas["ask_n"]["signers"] + meas["ask_n"]["stake_locked_at"]),
          json.dumps(meas))

    for k, want in ((1, True), (2, False)):
        reset()
        w = fresh(f"a6_{k}")
        for v in verifier_places(P, lab.roster, w.head)[:k]:
            g.set_clock(v, trusted=False)
        c, r = upper(w)
        check(f"{k} of 5 verifiers cannot vouch for their clocks -> " + ("accepted (4 needed)" if want
              else "refused: payment stalls, nothing accepted"), r["accepted"] == want, r.get("why", ""))
    reset()
    w = fresh("a6_off")
    for v in verifier_places(P, lab.roster, w.head)[:2]:
        g.set_clock(v, offset_s=4 * B)
    c, r = upper(w)
    check("2 of 5 verifier clocks off by 80 ms (> B/2) -> refused", not r["accepted"], r.get("why", ""))

    reset()
    view = next(iter(g.views.values()))
    sid = "s00001"
    sg = gf.Signer(sid, n=4, seed=b"race")
    view.register("race-" + sid, sg.anchor)
    i, c_honest = sg.commit(b"pay $200 to payee")
    D = 10.0
    ok1 = view.receive_commit("race-" + sid, i, c_honest, D, D - 0.100)
    forged = gf.commitment(sid, i, sg.reveal(i), b"pay $900 to attacker")
    ok2 = view.receive_commit("race-" + sid, i, forged, D, D + 0.005)
    check("a commitment raced in 5 ms after the reveal is refused; the honest one stands",
          ok1 and not ok2 and view.refusals[-1][0] == "late")

    for on in (False, True):
        v2 = gf.TimedVerifier("late", B)
        sx = gf.Signer("sx", n=64, seed=b"s5")
        v2.register("sx", sx.anchor, sx.n, *((0.0, 0.1) if on else ()))
        won = []
        for i in (1, 2, 3, 4):
            c_f = gf.commitment("sx", i, sx.reveal(i), b"payment B, never signed")
            v2.receive_commit("sx", i, c_f, 0.8, 0.45)
            won.append(v2.check("sx", i, sx.reveal(i), b"payment B, never signed", 0.85))
        check(f"S5 late key, timetable {'on: no forgery on any past slot' if on else 'off: forged'}",
              any(won) != on, str(won))
    reset()
    w, w2 = fresh("s5a"), fresh("s5b")
    cs, r = upper(w)
    s = next(iter(cs.sigs))
    i = cs.sigs[s]["gfc"]["i"]
    forged = gf.commitment(g.chain_id(s), i, g.signer(s).reveal(i), b"forged")
    vs = verifier_places(P, lab.roster, w2.head)
    check("S5 in the network: a key out for one payment forges at no verifier of another",
          r["accepted"] and not any(g.views[v].receive_commit(g.chain_id(s), i, forged, g.now + 1.0, g.now + 0.001) for v in vs))

    v3 = gf.TimedVerifier("seal", B)
    v3.register("sx", sx.anchor, sx.n, 0.0, 0.1)
    r1, m1 = b"r" * 32, b"a body the signer then refused"
    v3.receive_commit("sx", 5, sx.commit_at(5, gf.sealed(m1, r1)), None, 0.3)
    check("a signer that commits, then refuses, has signed nothing once its key is out; with r it opens",
          not v3.check("sx", 5, sx.reveal(5), m1, 0.6) and not v3.check("sx", 5, sx.reveal(5), gf.sealed(m1, b"x" * 32), 0.6)
          and v3.check("sx", 5, sx.reveal(5), gf.sealed(m1, r1), 0.6))

    v4 = gf.TimedVerifier("ooo", B)
    v4.register("sx", sx.anchor, sx.n, 0.0, 0.1)
    for i, m in ((5, b"a"), (5, b"b"), (7, b"c")):
        v4.receive_commit("sx", i, sx.commit_at(i, m), None, 0.3)
    check("keys arriving out of order, and two messages in one slot, all check; another message does not",
          v4.check("sx", 7, sx.reveal(7), b"c", 0.9) and v4.check("sx", 5, sx.reveal(5), b"a", 0.9)
          and v4.check("sx", 5, sx.reveal(5), b"b", 0.9) and not v4.check("sx", 5, sx.reveal(5), b"d", 0.9)
          and not v4.check("sx", 5, sx.reveal(6), b"a", 0.9))
    check("a slot further ahead than the limit, and one past the end of the chain, are refused",
          not v4.receive_commit("sx", 60, b"0" * 32, None, 0.3) and not v4.receive_commit("sx", 65, b"0" * 32, None, 6.0))
    g_now, g.now = g.now, g.chain_len * g.slot + 1.0
    check("chain used up: the seat gives no commitment (one refuser), no error", g.commit_at_sign(s, b"m") is None)
    g.now = g_now

    def ed_forgery(w, how):
        req = w.sign_owner(w.build([{"payee": payees.account, "amount": 200_000_000}], [], epoch=lab.roster.current()))
        bd = req.digest()
        for s in lab.places(w):
            c = lab.net.checkers[s]
            req.sigs[s] = {"serial": 1, "sig": c._sig(bd, 1).hex()}
            if how == "its own":
                i, r = g.slot_for(g.now), os.urandom(32)
                req.sigs[s]["gfc"] = {"i": i, "c": gf.commitment(s, i, os.urandom(32), b"x").hex(), "r": r.hex()}
            elif how == "carried over":
                other = cs.sigs.get(s) or next(iter(cs.sigs.values()))
                req.sigs[s]["gfc"] = dict(other["gfc"])
        return req
    for on in (False, True):
        P.fixes["accept_both_signatures"] = on
        got = {}
        for how in ("none", "its own", "carried over"):
            reset()
            w = fresh(f"a8_{how}_{on}")
            f8, n_ok, whys = ed_forgery(w, how), 0, set()
            for v in verifier_places(P, lab.roster, w.head):
                try:
                    n_ok += "sig" in lab.net.checkers[v].accept(f8)
                except Refused as e:
                    whys.add(e.why)
            got[how] = n_ok
            if on and not all("pass both signature checks" in x for x in whys):
                got[how] = f"refused for another reason: {whys}"
        check(f"S6, check in the accept step {'on: no verifier accepts a payment with only Ed25519 forged' if on else 'off: every verifier accepts it'}",
              all(x == (0 if on else P.v) for x in got.values()), str(got))

    def chain_forgery(w, chains):
        req = w.sign_owner(w.build([{"payee": payees.account, "amount": 200_000_000}], [], epoch=lab.roster.current()))
        bd, i, n_ok, whys = req.digest(), g.slot_for(g.clock()), 0, set()
        vs = verifier_places(P, lab.roster, w.head)
        for s in lab.places(w):
            r = os.urandom(32)
            c = gf.commitment(g.chain_id(s), i, chains[s].key(i), gf.sealed(gf_msg(bd, s), r)).hex()
            req.sigs[s] = {"serial": 1, "sig": lab.net.checkers[s]._sig(bd, 1).hex(), "gfc": {"i": i, "c": c, "r": r.hex()}}
            g.sent_at[(s, c)] = g.clock()
        for v in vs:
            try:
                n_ok += "sig" in lab.net.checkers[v].accept(req)
            except Refused as e:
                whys.add(e.why)
        return n_ok, whys
    seats = [c.seat for c in lab.checkers]
    for on in (False, True):
        P.fixes["gf_secret_chains"] = on
        g = s1.GFNet(lab, D_off=D_OFF, B=B)
        reset()
        w = fresh(f"a20_{on}")
        n_ok, whys = chain_forgery(w, {s: gf.Signer(s, n=g.chain_len, seed=H("gf-seed", s, g.seed)) for s in lab.places(w)})
        check(f"S20, {'secret chains: no verifier accepts' if on else 'chains from the public seed: every verifier accepts'}"
              " a payment forged from them", n_ok == (0 if on else P.v) and
              all("pass both signature checks" in x for x in whys), f"{n_ok} {whys or ''}")
    for on in (False, True):
        P.fixes["gf_chain_by_key"] = on
        g = s1.GFNet(lab, D_off=D_OFF, B=B)
        reset()
        old = {s: g.signer(s) for s in seats}
        lab.eject(set(seats))
        w = fresh(f"a21_{on}")
        n_ok, whys = chain_forgery(w, old)
        check(f"S20, every seat changed hands, {'one chain per key: no verifier accepts' if on else 'chain kept by the seat: every verifier accepts'}"
              " a payment forged by the former holders", n_ok == (0 if on else P.v) and
              all("pass both signature checks" in x for x in whys), f"{n_ok} {whys or ''}")
    c, r = upper(fresh("a22"))
    check("S20, the new holders sign on their own chains -> accepted", r["accepted"]
          and s1.acceptance_ok(P, lab.roster, g, c) is None, r.get("why", ""))
    w = fresh("a23")
    lab.eject({lab.places(w)[0]})
    c, r = upper(w)
    check("S20, one signer replaced while the head is open -> accepted on the others", r["accepted"], r.get("why", ""))
    payees = lab.open_account("payee2", 0)
    cs, r = upper(fresh("a24"))

    reset()
    w = fresh("a8b")
    cert8 = w.collect(w.build([{"payee": payees.account, "amount": 200_000_000}], [], epoch=lab.roster.current()))
    w.advance(cert8)
    w.acceptance(cert8)
    check("honest payment by the plain wallet path -> both signatures checked at the verifiers, accepted",
          s1.acceptance_ok(P, lab.roster, g, cert8) is None and len(g.confirmed[cert8.digest()]) >= P.u)
    v0 = lab.net.checkers[verifier_places(P, lab.roster, cert8.spent_head())[0]]
    hook, v0.gf_check = v0.gf_check, None
    try:
        v0.accept(cert8)
        closed = False
    except Refused as e:
        closed = "cannot check" in e.why
    v0.gf_check = hook
    check("a verifier with no Guy Fawkes view refuses a stage-one payment (fails closed)", closed)

    reset()
    fold, rw = s1.wire(lab, g, payees.account, 300_000_000)
    rows["honest_wire"] = rw
    check("honest wire admitted with both signatures", fold is not None and rw["confirmed"] == P.v, str(rw))
    reset()
    seats = [c.seat for c in lab.checkers]
    fold, rw = s1.wire(lab, g, payees.account, 300_000_000, tamper_ed=seats[:16])
    check("wire: 16 of 40 Ed25519 signatures junk, Guy Fawkes intact -> refused (core check fails)",
          fold is None and rw["core"] is not None, str(rw))
    reset()
    g.behavior.update({s: "no_commit" for s in seats[:16]})
    fold, rw = s1.wire(lab, g, payees.account, 300_000_000)
    check("wire: 16 of 40 seats give no Guy Fawkes commitment, Ed25519 intact -> refused",
          fold is None and rw["core"] is None and rw["confirmed"] == 0, str(rw))
    reset()
    g.behavior.update({s: "no_commit" for s in seats[:8]})
    fold, rw = s1.wire(lab, g, payees.account, 300_000_000)
    check("wire: 8 of 40 seats give no commitment (80% of stake both) -> admitted", fold is not None, str(rw))
    reset()
    w = lab.open_account("w9", 0)
    fold, rw = s1.wire(lab, g, w.account, 300_000_000)
    c, r = s1.pay(lab, g, w, [], [fold])
    check("an admitted stage-one wire folds into an account", c.accept and w.balance() == 300_000_000,
          str(w.balance()))

    from ecash2.core import Stall, wire_msg
    for on in (False, True):
        reset()
        P.fixes["wire_both_signatures"] = on
        w = lab.open_account(f"w12_{on}", 0)
        fake = {"rail": "ACH", "ext_id": f"ACH-fake-{on}", "amount": 300_000_000, "payee": w.account,
                "epoch": lab.roster.current()}
        q = {c.seat: c.sk.sign(wire_msg(fake)).signature.hex() for c in lab.checkers}
        why = ""
        try:
            w.pay([], [{"kind": "wire", "wire": fake, "quorum": q}])
        except (Refused, Stall) as e:
            why = getattr(e, "why", str(e))
        check(f"S6, wire approval checks both signatures, {'on: the forged wire is refused' if on else 'off: $300 from nothing'}",
              (w.balance() == 0 and "both signatures" in why) if on else w.balance() == 300_000_000, why)

    for on in (False, True):
        reset()
        P.fixes["stage1_recommit"] = on
        w = fresh(f"a24b_{on}")
        vs = verifier_places(P, lab.roster, w.head)
        for s in lab.places(w):
            for v in vs:
                g.commit_delay_extra[(s, v)] = float("inf")
        c, r = upper(w)
        stuck = not r["accepted"] and c.accept is None
        reset()
        n_new = w.recommit(c)
        before = {s: c.sigs[s]["sig"] for s in c.sigs}
        try:
            w.acceptance(c)
        except Refused:
            pass
        ok = bool(c.accept) and s1.acceptance_ok(P, lab.roster, g, c) is None
        check(f"S24, all commitments lost, {'asked for fresh ones: accepted' if on else 'no way to ask: stuck for good'}",
              stuck and ok == on and n_new == (len(c.sigs) if on else 0) and before == {s: c.sigs[s]["sig"] for s in c.sigs},
              f"{n_new} fresh commitments")
    other = w.build([{"payee": payees.account, "amount": 250_000_000}], [], epoch=lab.roster.current())
    spent = dict(other.body, old_head=c.body["old_head"])
    low = fresh("a24c")
    unsigned = low.build([{"payee": payees.account, "amount": 200_000_000}], [], epoch=lab.roster.current()).body
    no = []
    for body in (spent, unsigned, {}, None, cert2.body):
        try:
            no.append(lab.net.checkers[next(iter(c.sigs))].recommit(body))
        except Refused as e:
            no.append(None)
    check("S24, no commitment for another body of the head, one never signed, junk, or a payment under $100",
          no == [None] * 5, str(no))

    reset()
    w = fresh("a13")
    c, r = upper(w, gap=0.050)
    rows["gap_50ms"] = r
    check("acceptance request 50 ms after signing: accepted, with a wait measured and reported",
          r["accepted"] and r["wait_s"] > 0, f"wait {r['wait_s']*1000:.0f} ms (MODELED delays)")

    total = time.time() - t0
    passed = sum(RESULTS)
    print(f"{'ALL PASS' if passed == len(RESULTS) else 'FAILURES'}: {passed} of {len(RESULTS)} in {total:.1f} s")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gf_stage1_test.json")
    with open(out, "w") as f:
        json.dump({"passed": passed, "total": len(RESULTS), "seconds": round(total, 1), "D_off": D_OFF, "B": B,
                   "rows": rows}, f, indent=1, default=str)
    return 0 if passed == len(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
