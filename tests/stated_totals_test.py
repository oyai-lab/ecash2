import copy
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, verifier_places, valid_signers, sig_msg, sig_msg_t,
                         split_sig, stake_share, totals_check, totals_inconsistent, confession_ok, TotalsRecord,
                         open_floor, body_digest)

SMALL = dict(n=5, m=7, v=5, u=4)
RESULTS, ROWS = [], {}

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def accepts(lab, cert):

    ok, why = 0, None
    for s in verifier_places(lab.P, lab.roster, cert.spent_head()):
        try:
            lab.net.checkers[s].accept(cert)
            ok += 1
        except Refused as e:
            why = why or getattr(e, "why", str(e))
    return ok, why

def resign(lab, cert, seat, total=None, epoch=None):

    ent, c = cert.sigs[seat], lab.net.checkers[seat]
    if total is None:
        ent["sig"] = c.sk.sign(sig_msg(cert.digest(), seat, ent["serial"])).signature.hex()
    else:
        ent["sig"] = (c.sk.sign(sig_msg_t(cert.digest(), seat, ent["serial"], total, epoch)).signature +
                      total.to_bytes(8, "big") + epoch.to_bytes(4, "big")).hex()

def main():
    t0 = time.time()
    P = Params(**SMALL, stated_totals=True)
    lab = Lab(P, seats=12, seed=5, stake=2_000_000_000)
    a = lab.open_account("alice", 50_000_000)
    b = lab.open_account("bob", 0)

    c1 = a.pay([{"payee": b.account, "amount": 1_000_000}])
    check("honest payment accepted with stated totals", getattr(a, "accept_error", None) is None and c1.accept is not None,
          str(getattr(a, "accept_error", None)))
    sizes = sorted({len(bytes.fromhex(s["sig"])) for s in c1.sigs.values()})
    check("each signature is 64 + 12 bytes: the total travels inside it", sizes == [76], f"sizes {sizes}")
    ROWS["signature_bytes"] = sizes
    why, rows = totals_check(P, lab.roster, c1)
    check("every signer's stated total is signed and covered", why is None and len(rows) == len(c1.sigs),
          f"{len(rows)} rows; totals {sorted(r[2] for r in rows)}")
    vs = verifier_places(P, lab.roster, c1.spent_head())
    kept = sum(1 for v in vs if any(r[0] in lab.net.checkers[v].total_rows for r in rows))
    check("verifiers keep (seat, serial, total, epoch) statements", kept >= P.u, f"{kept} of {len(vs)} verifiers")
    t1 = {r[0]: r[2] for r in rows}
    c2 = a.pay([{"payee": b.account, "amount": 2_000_000}])
    _, rows2 = totals_check(P, lab.roster, c2)
    both = [r for r in rows2 if r[0] in t1]
    check("a seat that signs again in the epoch states at least the earlier total plus this payment",
          getattr(a, "accept_error", None) is None and both and all(r[2] >= t1[r[0]] + 2_000_000 for r in both),
          f"{len(both)} seats signed both")

    w = lab.open_account("carol", 50_000_000)
    raw = w.collect(w.build([{"payee": b.account, "amount": 1_000_000}], []))
    old = copy.deepcopy(raw)
    for seat in valid_signers(P, lab.roster, old):
        resign(lab, old, seat)
    ok, why = accepts(lab, old)
    check("certificate whose signatures state no total -> refused", ok == 0, why)

    bad = copy.deepcopy(raw)
    for s in bad.sigs.values():
        sig = bytearray(bytes.fromhex(s["sig"]))
        sig[71] ^= 1
        s["sig"] = bytes(sig).hex()
    ok, why = accepts(lab, bad)
    check("stated total altered after signing -> refused", ok == 0, why)

    big = copy.deepcopy(raw)
    over = int(2_000_000_000 / stake_share(P)) + 1
    seats = valid_signers(P, lab.roster, big)
    for seat in seats[: len(seats) - P.n + 1]:
        resign(lab, big, seat, over, split_sig(bytes.fromhex(big.sigs[seat]["sig"]))[2])
    why4, _ = totals_check(P, lab.roster, big)
    ok, why = accepts(lab, big)
    check("seats stating totals beyond their stake leave too few -> refused", why4 is not None and ok == 0, why4)

    ok, why = accepts(lab, raw)
    check("the same certificate unaltered -> accepted", ok >= P.u, f"{ok} verifiers accept")

    for i in range(6):
        a.pay([{"payee": b.account, "amount": 100_000 * (i + 1)}])
    conf = [c for s in lab.net.checkers.values() for c in s.confessions]
    check("honest seats, 9 payments in one epoch: no confession anywhere", not conf, f"{len(conf)} confessions")

    rec = TotalsRecord(P, lab.roster)
    ep = lab.roster.current()
    for c in lab.net.checkers.values():
        c.publish_totals(rec, ep)
    stmts = sum(len(v) for v in rec.rows.values())
    check("public record, honest epoch: no seat caught", not rec.caught(), f"{stmts} statements published")

    LOW = 50_000
    liar = sorted(c1.sigs)[0]
    lab.net.checkers[liar].total_hook = lambda t: LOW
    signed = 0
    for i in range(12):
        c = a.pay([{"payee": b.account, "amount": 50_000}])
        signed += liar in c.sigs
        if any(s[0] == liar for v in lab.net.checkers.values() for s in v.confessions):
            break
    found = [s for v in lab.net.checkers.values() for s in v.confessions if s[0] == liar]
    check("understating seat -> confession at a verifier that saw two statements; payments still accepted",
          found and confession_ok(P, lab.roster, found[0]) and getattr(a, "accept_error", None) is None,
          f"signed {signed} payments after turning liar; {len(found)} confessions")
    others = {s[0] for v in lab.net.checkers.values() for s in v.confessions} - {liar}
    check("no honest seat named in any confession", not others, str(sorted(others)))

    rec2 = TotalsRecord(P, lab.roster)
    hon = next((v for v in lab.net.checkers.values() if liar in v.total_rows and
                any(r[0] > LOW for r in v.total_rows[liar].values())), None)
    lie = next((v for v in lab.net.checkers.values() if liar in v.total_rows and
                any(r[0] == LOW for r in v.total_rows[liar].values())), None)
    if hon is not None and lie is not None:
        s_hon = max((sr, r) for sr, r in hon.total_rows[liar].items() if r[0] > LOW)
        s_lie = max((sr, r) for sr, r in lie.total_rows[liar].items() if r[0] == LOW)
        rec2.publish({liar: {s_hon[0]: s_hon[1]}})
        rec2.publish({liar: {s_lie[0]: s_lie[1]}})
    caught = liar in rec2.caught() and all(confession_ok(P, lab.roster, cf) for cf in rec2.confessions)
    check("public record: one statement from each of two verifiers -> caught, confession checks", caught,
          f"{len(rec2.confessions)} confessions")

    for _ in range(50):
        if any(s != liar and s in c2.sigs for s in c1.sigs):
            break
        c2 = a.pay([{"payee": b.account, "amount": 50_000}])
    honest = next(s for s in c1.sigs if s != liar and s in c2.sigs)
    fake = (honest, [(c1.body, c1.sigs[honest]["serial"], c1.sigs[honest]["sig"]),
                     (c2.body, c2.sigs[honest]["serial"], c2.sigs[honest]["sig"])])
    check("an honest seat's consistent pair is not a confession", not confession_ok(P, lab.roster, fake))

    f = open_floor(P, c2.body)
    check("rule: same epoch, later serial, total below earlier + floor -> inconsistent; at or above -> consistent",
          totals_inconsistent((1, 5, 0, 0), (2, 5 + f - 1, 0, f)) and not totals_inconsistent((1, 5, 0, 0), (2, 5 + f, 0, f))
          and not totals_inconsistent((1, 9, 0, 0), (2, 1, 1, f)) and totals_inconsistent((1, 9, 1, 0), (2, 20, 0, f)))

    lab.tick(P.fold_window + 2)
    a.pay([{"payee": b.account, "amount": 10_000}])
    others = {s[0] for v in lab.net.checkers.values() for s in v.confessions} - {liar}
    check("after expiry a lower total in a later epoch -> no honest confession", not others, str(sorted(others)))

    def s11(name, f, off=True):
        for on in (False, True):
            P.fixes["totals_sound"] = P.fixes["open_durable"] = on
            got, detail = f(on)
            check(f"S11 {'on' if on else 'off'}: {name}", got == ((not on) if off else on), detail)
        P.fixes["totals_sound"] = P.fixes["open_durable"] = True

    seat = honest
    ch = lab.net.checkers[seat]

    def stmt(body, serial, t, te):
        sig = ch.sk.sign(sig_msg_t(body_digest(body), seat, serial, t, te)).signature
        return body, serial, (sig + t.to_bytes(8, "big") + te.to_bytes(4, "big")).hex()
    T = c1.body["new_head"]["epoch"]
    reuse = (seat, [stmt(c1.body, 900, 5_000_000, T), stmt(c2.body, 900, 5_000_000, T)])
    s11("one serial on two payments hides a total: it passes as consistent",
        lambda on: (not confession_ok(P, lab.roster, reuse), ""))

    lawful = (seat, [stmt(c1.body, 9, 5_000_000, T), stmt(c2.body, 10, 8_000_000, T)])
    as_text = (seat, [(c1.body, "9", lawful[1][0][2]), (c2.body, "10", lawful[1][1][2])])
    check("S11: the two statements are lawful as signed", not confession_ok(P, lab.roster, lawful))
    s11("serials sent as text turn an honest seat's two statements into a confession",
        lambda on: (confession_ok(P, lab.roster, as_text), ""))

    def low(on):
        w2 = lab.open_account("low" + str(on), 50_000_000)
        c = w2.collect(w2.build([{"payee": b.account, "amount": 1_000_000}], []))
        for x in valid_signers(P, lab.roster, c):
            resign(lab, c, x, 1, split_sig(bytes.fromhex(c.sigs[x]["sig"]))[2])
        ok, why = accepts(lab, c)
        return ok >= P.u, f"{ok} verifiers accept; {why}"
    s11("totals below the very payment they are signed on are accepted", low)

    def odd(on):
        w2 = lab.open_account("odd" + str(on), 50_000_000)
        c = w2.collect(w2.build([{"payee": b.account, "amount": 1_000_000}], []))
        for x in valid_signers(P, lab.roster, c):
            resign(lab, c, x, 1_000_000, lab.roster.current() + 1000 + c.sigs[x]["serial"])
        ok, why = accepts(lab, c)
        return ok >= P.u, f"{ok} verifiers accept; {why}"
    s11("totals stated for an epoch far ahead are accepted, so no two are ever compared", odd)

    def accuse(on):
        rec3 = TotalsRecord(P, lab.roster)
        rec3.publish({seat: {1: (9_000_000, T, 0, c1.body, "00" * 76, b"a"), 2: (1, T, 0, c2.body, "00" * 76, b"b")}})
        return seat in rec3.caught(), ""
    s11("made-up rows put an honest seat on the public list", accuse)

    def restart(on):
        lab2 = Lab(P, seats=12, seed=9 + on, stake=2_000_000_000)
        x, y = lab2.open_account("x", 50_000_000), lab2.open_account("y", 0)
        x.pay([{"payee": y.account, "amount": 3_000_000}])
        for c in lab2.net.checkers.values():
            c.reload()
        for _ in range(6):
            x.pay([{"payee": y.account, "amount": 10_000}])
        bad = {z[0] for v in lab2.net.checkers.values() for z in v.confessions if confession_ok(P, lab2.roster, z)}
        return bool(bad), f"{len(bad)} honest seats with a valid confession against them"
    s11("an honest seat that restarts states too low a total and confesses", restart)

    def hands(on):
        lab2 = Lab(P, seats=12, seed=21 + on, stake=2_000_000_000)
        x, y = lab2.open_account("x", 50_000_000), lab2.open_account("y", 0)
        for _ in range(3):
            x.pay([{"payee": y.account, "amount": 3_000_000}])
        lab2.eject(list(lab2.roster.epochs[-1]))
        x2 = lab2.open_account("x2", 50_000_000)
        for _ in range(3):
            x2.pay([{"payee": y.account, "amount": 10_000}])
        bad = {z[0] for v in lab2.net.checkers.values() for z in v.confessions if confession_ok(P, lab2.roster, z)}
        rec4 = TotalsRecord(P, lab2.roster)
        old = [v for t in lab2.net.tenures.values() for v in t]
        for v in old + list(lab2.net.checkers.values()):
            v.publish_totals(rec4)
        bad |= {z[0] for z in rec4.confessions if confession_ok(P, lab2.roster, z)}
        return bool(bad), f"{len(bad)} honest seats with a valid confession against them"
    s11("a seat that changed hands: the old and new holders' statements make a confession", hands)

    total = time.time() - t0
    passed = sum(RESULTS)
    print(f"{'ALL PASS' if passed == len(RESULTS) else 'FAILURES'}: {passed} of {len(RESULTS)} in {total:.1f} s")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "stated_totals_test.json"),
              "w") as f:
        json.dump({"passed": passed, "total": len(RESULTS), "seconds": round(total, 1), "rows": ROWS}, f, indent=1)
    return 0 if passed == len(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
