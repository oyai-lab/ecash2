import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from ecash2 import core, spread
from ecash2.core import Lab, Params, Refused
from attacks import fork, shape

LINES = []

def say(s):
    print(s, flush=True)
    LINES.append(s)

def check(name, ok):
    say(f"[{'PASS' if ok else 'FAIL'}] {name}")
    return ok

def double_spend(lab, name):

    P = lab.P
    w = lab.open_account(name, 5_000_000)
    x, y = lab.open_account(name + "_x", 0), lab.open_account(name + "_y", 0)
    places, _ = shape(lab, w, honest_places=range(P.m - P.n), honest_verifiers=P.v - P.u + 1)
    honest = [s for s in places if lab.net.checkers[s].behavior == "honest"]
    a = fork(w, [{"payee": x.account, "amount": 1_000_000}], skip_refusers=False)
    b = fork(w, [{"payee": y.account, "amount": 1_000_000}], avoid=honest)
    return core.ser(a), core.ser(b)

def anonymity(n_nodes, spies_frac, trials, stem, seed):

    rnd = random.Random(seed)
    hit = n = hit1 = n1 = 0
    for t in range(trials):
        g = spread.Overlay([f"n{i}" for i in range(n_nodes)], seed=rnd.random())
        spies = set(rnd.sample(g.nodes, int(spies_frac * n_nodes)))
        origin = rnd.choice([x for x in g.nodes if x not in spies])
        sp = spread.Spreader(g, lambda a, b: True, {x: "spy" for x in spies}, seed=rnd.random(), stem=stem)
        mid = sp.inject(origin, b"a%d" % t, b"b%d" % t)
        sp.run()
        rows = sorted(r for r in sp.spy_log if r[4] == mid)
        if not rows:
            continue
        n += 1
        hit += rows[0][2] == origin
        if rows[0][3] == "stem":
            n1 += 1
            hit1 += rows[0][2] == origin
    return hit / max(n, 1), n, hit1 / max(n1, 1), n1

def main():
    t0 = time.time()
    oks = []
    P = Params(n=75, m=81, v=17, u=15)
    lab = Lab(P, seats=300, seed=7)
    a, b = double_spend(lab, "alice")
    say(f"evidence: two certificates of {len(a)} and {len(b)} bytes; read_notice names "
        f"{len(core.read_notice(P, lab.roster, a, b) or [])} seats (MEASURED)")

    rnd = random.Random(19)
    seats = [c.seat for c in lab.checkers]
    g = spread.Overlay(seats, seed=19)
    drop = set(rnd.sample(seats, len(seats) // 5))
    honest = [s for s in seats if s not in drop]
    origin = honest[0]
    sp = spread.Spreader(g, spread.notice_check(P, lab.roster), {s: "drop" for s in drop}, seed=19)
    mid = sp.inject(origin, a, b)
    sp.run()
    reach = g.reachable(origin, set(honest))
    got = sp.holders(mid)
    last = max(sp.got[(x, mid)] for x in reach)
    say(f"1. {len(reach)} of {len(honest)} honest nodes connected through honest nodes; {len(got & reach)} got it; "
        f"last at {last:.2f} s simulated; {sp.sent} messages; {sp.checks} checks (MEASURED, delays ASSUMED)")
    oks.append(check("1a every honest node connected to the origin through honest nodes gets the evidence",
                     reach <= got))
    oks.append(check("1b each node checks a piece once at most", sp.checks <= len(seats)))

    g2 = spread.Overlay(seats, seed=5)
    sp2 = spread.Spreader(g2, lambda x, y: True, seed=5)
    o2 = seats[1]
    first = sp2.own[o2]
    beh = {first: "drop"}
    sp2.behavior = beh
    m2 = sp2.inject(o2, b"x", b"y")
    sp2.run()
    r2 = g2.reachable(o2, set(seats) - {first})
    oks.append(check("1c the origin's own relay drops it: the fail-safe timer fluffs it to every other node",
                     r2 <= sp2.holders(m2)))

    cb = core.deser(b)
    cb.sigs = {k: dict(v, sig="00" * 64) for k, v in cb.sigs.items()}
    cb.accept = {k: "00" * 64 for k in (cb.accept or {})}
    bad = core.ser(cb)
    sp3 = spread.Spreader(g, spread.notice_check(P, lab.roster), seed=3)
    m3 = sp3.inject(origin, a, bytes(bad))
    sp3.run()
    oks.append(check("1d made-up evidence (signatures blanked): the origin's own check stops it, nothing sent",
                     sp3.sent == 0 and spread.notice_check(P, lab.roster)(a, bytes(bad)) is False))
    sp4 = spread.Spreader(g, spread.notice_check(P, lab.roster), seed=4)
    m4 = spread.evidence_id(a, bytes(bad))
    sp4.blobs[m4] = (a, bytes(bad))
    liar = honest[1]
    to = g.out[liar][0]
    sp4._send(0.0, "stem", to, liar, m4)
    sp4.run()
    oks.append(check("1e a lying node's made-up evidence goes no further than the honest node it was sent to",
                     sp4.sent == 1 and sp4.holders(m4) == {to}))

    pr_s, n_s, pr1_s, n1_s = anonymity(400, 0.10, 300, True, 1)
    pr_d, n_d, pr1_d, n1_d = anonymity(400, 0.10, 300, False, 1)
    say(f"2. 400 nodes, 10% spies, 300 trials each (MEASURED): first-spy precision with stem {pr_s:.3f} "
        f"(of {n_s}), without stem (fluff only) {pr_d:.3f} (of {n_d}); a spy one hop down the stem names the origin "
        f"{pr1_s:.3f} of the time (of {n1_s})")
    oks.append(check("2a the stem lowers the first-spy precision to under half of plain fluffing", pr_s < 0.5 * pr_d))
    oks.append(check("2b a spy that gets it on the stem cannot tell its sender is the origin (precision under 0.5)",
                     n1_s > 20 and pr1_s < 0.5))

    board = spread.Board(P, lab.roster)
    named = set(core.read_notice(P, lab.roster, a, b))
    presenter = next(c for c in lab.checkers if c.seat in honest and c.seat not in named)
    sk, addr = spread.fresh_address()
    stake_before = {s: lab.roster.stake.get(s, 0) for s in seats}
    r = board.present(a, b, addr)
    say(f"3. present: {len(r['removed'])} seats removed, {r['burned']} burned, share {r['share']} "
        f"({r['share'] / max(r['burned'], 1):.3f} of it; ASSUMED 1/10) (MEASURED)")
    oks.append(check("3a the pair burns every named seat's whole stake and removes the seat",
                     r["burned"] == sum(stake_before[s] for s in r["removed"]) and r["removed"]
                     and all(s in lab.roster.tombstoned and lab.roster.stake[s] == 0 for s in r["removed"])))
    oks.append(check("3b the first presenter is owed its share, the rest stays in the fund",
                     board.owed[addr] == r["burned"] // 10 and board.fund() + board.shares_total == lab.roster.burned))
    r2 = board.present(b, a, spread.fresh_address()[1])
    oks.append(check("3c a later presenter of the same pair (either order) is owed nothing",
                     r2["share"] == 0 and r2["burned"] == 0 and len(board.owed) == 1))
    try:
        board.present(a, bytes(bad), spread.fresh_address()[1])
        oks.append(check("3d made-up evidence is refused at the consensus", False))
    except Refused:
        oks.append(check("3d made-up evidence is refused at the consensus", True))
    anon = lab.open_account("anon", 0)
    before = anon.balance()
    other = spread.fresh_address()[0]
    try:
        board.redeem(lab, addr, anon.account, other.sign(spread.redeem_msg(addr, anon.account)).signature)
        oks.append(check("3e a claim signed by another key is refused", False))
    except Refused:
        oks.append(check("3e a claim signed by another key is refused", True))
    wire = board.redeem(lab, addr, anon.account, sk.sign(spread.redeem_msg(addr, anon.account)).signature)
    anon.pay([], [wire])
    gain = anon.balance() - before
    say(f"   redeemed into a fresh account: balance up by {gain}, share {r['share']} (MEASURED)")
    oks.append(check("3f the share is paid into the account the one-time key names", 0 < gain <= r["share"]))
    try:
        board.redeem(lab, addr, anon.account, sk.sign(spread.redeem_msg(addr, anon.account)).signature)
        oks.append(check("3g the share is paid once", False))
    except Refused:
        oks.append(check("3g the share is paid once", True))
    keys = {vk.encode() for e in lab.roster.epochs for vk in [lab.roster.key(lab.roster.epochs.index(e), s)
                                                             for s in e] if vk is not None}
    text = repr(board.records) + repr(board.paid) + repr(board.owed)
    sk2, addr2 = spread.fresh_address()
    oks.append(check("3h unlinkable: the address is no seat's key; the consensus's records hold neither the presenter's "
                     "seat nor its key; the same node's next address is unrelated",
                     addr not in keys and presenter.seat not in text and presenter.vk.hex() not in text
                     and addr2 != addr and addr2 not in keys))

    pkg = os.path.join(HERE, "..", "ecash2")
    users = [f for f in os.listdir(pkg) if f.endswith(".py") and f != "spread.py"
             and ("import spread" in open(os.path.join(pkg, f)).read()
                  or "spread import" in open(os.path.join(pkg, f)).read())]
    oks.append(check("4 no module a payment runs through imports the spreading", users == []))

    say(f"{sum(oks)} of {len(oks)} passed in {time.time() - t0:.0f} s")
    os.makedirs(os.path.join(HERE, "..", "results"), exist_ok=True)
    with open(os.path.join(HERE, "..", "results", "evidence_spread_test.txt"), "w") as f:
        f.write("\n".join(LINES) + "\n")
    return all(oks)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
