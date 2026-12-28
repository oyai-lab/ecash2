import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally, leak
from ecash2.core import Lab, Params, Refused, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_tally_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PT(**more):
    kw = dict(miss_tally=True)
    kw.update(more)
    return Params(**seed_preset("c32", **kw))

def slots(lab, k, tag):
    out = []
    for i in range(k):
        a = lab.open_account(f"{tag}{i}", 2_000_000)
        lab.roster.slot_wait(a.head["round"] + 1)
        out.append(a.head)
    return out

def jury_count(lab, heads, x):
    return sum(1 for h in heads if misstally.jury_of(lab.P, lab.roster, h, x) is not None)

def t_params():
    P = Params()
    check("params.off_by_default", P.miss_tally is False and P.tally_min == 2 and P.tally_consensuses == 1)
    for bad in (dict(miss_tally=True), dict(miss_tally=True, seed_table=True, tally_min=0),
                dict(miss_tally=True, seed_table=True, tally_consensuses=0)):
        try:
            Params(**bad)
            check(f"params.refuses {bad}", False, "accepted")
        except ValueError as e:
            check(f"params.refuses {bad}", True, str(e)[:80])
    try:
        Params(**seed_preset("c32", miss_tally=True, stall_leak=True, miss_reports=False, miss_per_seat=False))
        check("params.stall_leak_still_needs_miss_reports", False, "accepted")
    except ValueError as e:
        check("params.stall_leak_still_needs_miss_reports", True, str(e)[:60])

def t_offpath():
    lab = Lab(Params(**seed_preset("c32")), seats=160, seed=1)
    ok = []
    for f in (lambda: lab.tally_send({}), lambda: lab.tally_close(), lambda: lab.tally_epoch()):
        try:
            f()
            ok.append(False)
        except Refused:
            ok.append(True)
    check("offpath.refused_when_off", all(ok), ok)

def t_none_proven_one():
    P = PT()
    lab = Lab(P, seats=160, seed=41)
    heads = slots(lab, 6, "p")
    n0 = sum(lab.tally_send(h) for h in heads)
    e = lab.roster.current()
    check("none.no_statement_nothing_proven", n0 == 0 and not lab.tally_close(e), n0)

    seats = [c.seat for c in lab.checkers]
    cnt = {s: jury_count(lab, heads, s) for s in seats}
    x = max(seats, key=lambda s: (cnt[s], s))
    y = next(s for s in sorted(seats) if cnt[s] == 1)
    lab.set_behavior([x], "silent")
    kept = sum(lab.tally_send(h) for h in heads)
    lab.set_behavior([x], "honest")
    lab.set_behavior([y], "silent")
    hy = next(h for h in heads if misstally.jury_of(P, lab.roster, h, y) is not None)
    kept += lab.tally_send(hy)
    lab.set_behavior([y], "honest")
    proven = lab.tally_close(e)
    px, py = proven.get(x, []), proven.get(y, [])
    allok = all(misstally.proof_ok(P, lab.roster, ev, lab.roster.tally_book.heads()[tuple(ev["slot"])]) is None
                for evs in proven.values() for ev in evs)
    check("proven.each_jury_of_the_silent_seat_a_proof", len(px) == cnt[x] and allok and set(proven) <= {x, y},
          f"seat on {cnt[x]} juries, {len(px)} proven, {kept} statements kept")
    check("one.single_proven_miss_kept", len(py) == 1 and y not in misstally.penalized(P, lab.roster, e), len(py))
    shares = misstally.toll_shares(P, lab.roster, e, 1_000_000)
    check("proven.toll_share_lost_others_even", x not in shares and y in shares and len(set(shares.values())) == 1
          and len(shares) == 159, f"{len(shares)} shares of {next(iter(shares.values()))}")
    gone = lab.tally_epoch(e)
    check("proven.removed_next_epoch", gone == [x] and x not in lab.roster.epochs[-1], gone)
    return lab, heads, x

def t_frame():
    P = PT()
    lab = Lab(P, seats=160, seed=43)
    heads = slots(lab, 6, "f")
    pool = [c.seat for c in lab.checkers]
    rot = random.Random(5).sample(pool, 40)
    lab.set_behavior(rot, "rotten")
    victims = set()
    n = 0
    for h in heads:
        for places, _t in misstally.juries(P, lab.roster, h):
            honest = [s for s in places if s not in rot][:3]
            victims |= set(honest)
            st = misstally.statements(lab, h, accused=honest)
            n += lab.tally_send(h, st)
            check_jurors = {j for _s, _x, j, _g in st}
            if not check_jurors <= set(rot):
                check("frame.only_rotten_sign", False, "an honest juror signed")
                return
    proven = lab.tally_close(lab.roster.current())
    check("frame.rotten_quarter_proves_nothing", not proven and n > 0,
          f"{n} false statements filed against {len(victims)} answering seats; proven {len(proven)}")

def t_short_and_forged():
    P = PT()
    lab = Lab(P, seats=160, seed=47)
    heads = slots(lab, 4, "s")
    h = heads[0]
    sp = misstally.juries(P, lab.roster, h)[0][0]
    quiet = sp[:6]
    lab.set_behavior(quiet, "silent")
    n = lab.tally_send(h)
    proven = lab.tally_close(lab.roster.current())
    sig_proven = [ev for evs in proven.values() for ev in evs if ev["accused"] in quiet]
    check("short.below_threshold_no_proof", n > 0 and not sig_proven, f"{n} statements kept, none proven")
    lab.set_behavior(quiet, "honest")

    lab2 = Lab(PT(), seats=160, seed=49)
    hh = slots(lab2, 2, "g")[0]
    P2 = lab2.P
    places, t = misstally.juries(P2, lab2.roster, hh)[0]
    x = places[0]
    lab2.set_behavior([x], "silent")
    st = misstally.statements(lab2, hh)
    st = [s for s in st if s[1] == x]
    keep = st[:t]
    bad = list(keep)
    bad[0] = (bad[0][0], bad[0][1], bad[0][2], bytes(len(bad[0][3])))
    lab2.tally_send(hh, bad)
    pr = lab2.tally_close(lab2.roster.current())
    check("forged.bad_signature_not_counted_proof_short", not pr.get(x), f"{t} statements, one forged")
    lab3 = Lab(PT(), seats=160, seed=49)
    hh3 = slots(lab3, 2, "g")[0]
    places, t = misstally.juries(lab3.P, lab3.roster, hh3)[0]
    x = places[0]
    lab3.set_behavior([x], "silent")
    lab3.tally_send(hh3)
    ev = lab3.tally_close(lab3.roster.current())[x][0]
    R, P3 = lab3.roster, lab3.P
    ok = misstally.proof_ok(P3, R, ev, hh3) is None
    other = next(s for s in misstally.juries(P3, R, hh3)[1][0] if s not in places)
    off = next(c.seat for c in lab3.checkers if misstally.jury_of(P3, R, hh3, c.seat) is None)
    alts = {"accused": dict(ev, accused=places[1]), "short": dict(ev, signers=ev["signers"][:t - 1]),
            "off_jury": dict(ev, signers=sorted(ev["signers"][1:] + [off])),
            "repeated": dict(ev, signers=ev["signers"] + ev["signers"][-1:]),
            "checker_signs": dict(ev, signers=sorted(ev["signers"][1:] + [other])),
            "sig": dict(ev, sig=bytes.fromhex(ev["sig"])[::-1].hex())}
    why = {k: misstally.proof_ok(P3, R, a, hh3) for k, a in alts.items()}
    check("forged.altered_proofs_fail_true_passes", ok and all(why.values()), why)

def t_flood():

    P = PT()
    lab = Lab(P, seats=160, seed=59)
    h = slots(lab, 2, "d")[0]
    places, t = misstally.juries(P, lab.roster, h)[0]
    x = places[0]
    off = [c for c in lab.checkers if misstally.jury_of(P, lab.roster, h, c.seat) is None][:20]
    lab.set_behavior([c.seat for c in off] + places[:4], "rotten")
    s0 = misstally.slot(h)
    junk = [(s0, x, c.seat, misstally.sign(c, h, x)) for c in off]
    junk += [(s0, x, x, misstally.sign(lab.net.checkers[x], h, x))]
    dup = [(s0, x, j, misstally.sign(lab.net.checkers[j], h, x)) for j in places[1:4]] * 5
    kept = lab.tally_send(h, sorted(junk + dup, key=lambda q: (q[0], q[1], q[2])))
    book = lab.roster.tally_book
    row = book.tallies[0].pending.get((s0, x), {})
    check("flood.one_statement_a_seat_on_the_jury", kept == 3 and set(row) == set(places[1:4]) and
          not lab.tally_close(lab.roster.current()),
          f"{len(junk) + len(dup)} sent, {kept} kept, {len(book.tallies[0].refused)} refused")

def t_false():

    P = PT()
    lab = Lab(P, seats=160, seed=61)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    certs, named, rot = [], [], set()
    pool = [c.seat for c in lab.checkers]
    liars = random.Random(11).sample(pool, 60)
    for i in range(3):
        lab.roster.slot_wait(a.head["round"] + 1)
        h = a.head
        c = a.pay([{"payee": b.account, "amount": 1_000}])
        certs.append(c)
        lab.set_behavior(liars, "rotten")
        places = misstally.juries(P, lab.roster, h)[0][0]
        x = next(s for s in places if s in (c.sigs or {}) and s not in liars)
        st = misstally.statements(lab, h, accused=[x])
        lab.tally_send(h, st)
        lab.set_behavior(liars, "honest")
        rot |= {j for _s, _x, j, _g in st}
    e = lab.roster.current()
    for c in certs:
        named += lab.roster.tally_book.refute(P, lab.roster, c)
    proven = lab.tally_close(e)
    pen = misstally.penalized(P, lab.roster, e)
    twice = {j for j in rot if sum(1 for q, _x in named if q == j) >= 2}
    check("false.refuted_dropped_liars_penalized", named and {q for q, _x in named} <= set(liars) and
          not proven and pen == twice and twice,
          f"{len(named)} false statements refuted, {len(twice)} jurors with two, penalized {len(pen)}")

def t_route():

    import dataclasses
    P = PT(tally_consensuses=3)
    P1 = dataclasses.replace(P, tally_consensuses=1)
    lab = Lab(P, seats=160, seed=53)
    heads = slots(lab, 4, "r")
    pool = [c.seat for c in lab.checkers]
    quiet = random.Random(7).sample(pool, 4)
    lab.set_behavior(quiet, "silent")
    sts = [(h, misstally.statements(lab, h)) for h in heads]
    one = misstally.TallyBook(P1)
    for h, st in sts:
        lab.tally_send(h, st)
        one.send(P1, lab.roster, h, st)
    book = lab.roster.tally_book
    right = all(misstally.consensus_of(P, lab.roster, sl[3], x) == t.cid
                for t in book.tallies for (sl, x) in t.pending)
    used = sum(1 for t in book.tallies if t.pending)
    h, st = sts[0]
    wrong = [s for h2, st2 in sts for s in st2 if misstally.consensus_of(P, lab.roster, h2["epoch"], s[1]) != 0
             and h2 is h]
    if not wrong:
        h, st = next((h2, st2) for h2, st2 in sts
                     if any(misstally.consensus_of(P, lab.roster, h2["epoch"], s[1]) != 0 for s in st2))
        wrong = [s for s in st if misstally.consensus_of(P, lab.roster, h["epoch"], s[1]) != 0]
    t0 = book.tallies[0]
    nref = len(t0.refused)
    t0.take(P, lab.roster, h, wrong)
    refused = len(t0.refused) - nref == len(wrong) and len(wrong) > 0
    e = lab.roster.current()
    a = {u: len(v) for u, v in lab.tally_close(e).items()}
    b = {u: len(v) for u, v in one.close(P1, lab.roster, e).items()}
    check("route.own_consensus_only_same_result", right and refused and a == b and a,
          f"{used} of 3 consensuses hold statements; proven {a}; one consensus {b}; right {right}; "
          f"misrouted {len(wrong)} refused {refused}")

def t_stall():

    from ecash2 import miss
    P = PT(stall_leak=True, miss_reports=True, miss_per_seat=False)
    lab = Lab(P, seats=160, seed=57)
    pool = [c.seat for c in lab.checkers]
    silent = random.Random(9).sample(pool, 20)

    heads = slots(lab, 20, "t")
    lab.set_behavior(silent, "silent")
    before = dict(lab.roster.stake)
    items = [(r, h) for h in heads for r in [miss.report(lab, h)] if r is not None]
    lab.fold_misses(items)
    for h in heads:
        lab.tally_send(h)
    e = lab.roster.current()
    proven = lab.tally_close(e)
    pen = misstally.penalized(P, lab.roster, e)
    named = set(leak.silent_in_stall(dataclasses_off(P), lab.roster, e))
    burned = lab.stall_leak_epoch(e)
    prop = all(abs(burned[s] - int(before[s] * min(1.0, 0.01 * len(proven[s]) / 2))) <= 1 for s in burned)
    check("stall.named_in_stall_and_two_proven_lose_stake_in_proportion",
          leak.stall_epoch(P, lab.roster, e) and burned and set(burned) == (named & pen) and pen <= set(silent) and
          prop and all(lab.roster.stake[s] == before[s] for s in pool if s not in burned),
          f"{len(lab.roster.miss_book.stalls.get(e, {}))} slots stalled, {len(named)} named silent, "
          f"{len(proven)} with proofs, {len(pen)} at two or more, {len(burned)} burned")

def dataclasses_off(P):
    import dataclasses
    return dataclasses.replace(P, miss_tally=False)

def main():
    t_params()
    t_offpath()
    t_none_proven_one()
    t_frame()
    t_short_and_forged()
    t_flood()
    t_false()
    t_route()
    t_stall()
    fails = [r for r in RES if not r["pass"]]
    print(f"\n{len(RES) - len(fails)} of {len(RES)} passed, {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "seconds": round(time.time() - T0, 1),
               "env": {k: os.environ.get(k) for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}}, open(OUT, "w"), indent=1)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
