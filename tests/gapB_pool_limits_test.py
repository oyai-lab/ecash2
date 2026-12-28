import dataclasses
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Refused, default_params, seed_preset
from ecash2.desk import Desk
from ecash2.exchange import ref_prices, units
from ecash2.fxlimit import (ONE_POOL, LimitBoard, burn_overlimit, cert_ok, conversion_msg,
                            limits_in_currencies, seat_pool)
from ecash2.pools import lab_tiers

D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "pool_limits_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def params(**kw):
    base = dict(n=10, m=12, v=6, u=5, slash_hold=True, key_rotation=True, funded_counter=True, counter_limits=True,
                auction_drawn=True, auction_size=13)
    base.update(kw)
    return Params(**base)

def board(seats=30, tiers=False, **kw):
    lab = Lab(params(**kw), seats=seats, seed=5, stake=200 * D)
    if tiers:
        lab_tiers(lab, pool_size=18)
    return lab, LimitBoard.from_lab(lab, lab.P.counter_cap_usd, signers=lab.P.n, jury=lab.P.m)

def cheat(b, s, amount, cid):

    lim = b.nodes[s]
    with lim.lock:
        sig = lim.sk.sign(conversion_msg(b.cert.round, s, cid, 0, 1, amount, cert=lim.cert_d)).signature
        lim.log.append((cid, 0, 1, amount, sig))
        lim.eps.append(lim.epoch)

def main():
    t0 = time.time()
    q = units(ref_prices())

    check("off_in_Params", Params().auction_pool_limits is False)
    check("on_in_intro126", default_params().auction_pool_limits is True)
    check("earlier_intro126", Params(**seed_preset("intro126", auction_pool_limits=False)).auction_pool_limits is False)
    check("needs_counter_limits", refused(auction_pool_limits=True) is not None, refused(auction_pool_limits=True))
    check("bool_only", refused(funded_counter=True, counter_limits=True, auction_pool_limits=1) is not None)

    lab0, b0 = board()
    lab1, b1 = board(auction_pool_limits=True)
    c0, c1 = b0.new_round(q), b1.new_round(q)
    check("off.one_row_per_node", not c0.pooled and len(c0.limits) == 30)
    check("on.one_row_per_pool", c1.pooled and list(c1.limits) == [ONE_POOL] and c1.pool_epoch == b1.epoch,
          dict(rows=len(c1.limits), pool_epoch=c1.pool_epoch))
    same = all(c1.limits[ONE_POOL] == c0.limits[n] for n in c0.limits)
    check("on.same_figure_as_per_node", same, dict(row=c1.limits[ONE_POOL]))
    check("on.every_node_same_room", len({b1.nodes[n].room(0) for n in b1.nodes}) == 1)
    check("on.certificate_holds", cert_ok(c1, b1.auction.vks))
    check("on.digest_names_pools_not_nodes", c1.digest() != c0.digest())
    c1x = dataclasses.replace(c1, pool_epoch=(c1.pool_epoch or 0) + 1)
    check("on.digest_names_pool_epoch", c1x.digest() != c1.digest())

    R = lab1.roster
    s, other = sorted(b1.nodes)[3], sorted(b1.nodes)[4]
    L = b1.limit_of(s, 0)
    b1.nodes[s].sign("x1", 0, 1, L)
    try:
        b1.nodes[s].sign("x2", 0, 1, 1)
        past = False
    except Refused:
        past = True
    check("on.refused_past_pool_row", past)
    b1.nodes[other].sign("y1", 0, 1, b1.limit_of(other, 0))
    check("on.honest_at_limit_not_burned", b1.burn_node(R, other) is None and R.stake.get(other) > 0)
    cheat(b1, s, 1, "x3")
    st0 = R.stake.get(s)
    rec = b1.burn_node(R, s)
    check("on.cheater_past_pool_row_burns", rec is not None and R.stake.get(s) == 0, dict(before=st0))

    lab2, b2 = board(auction_pool_limits=True, auction_cert_bind=True)
    b2.new_round(q)
    s2 = sorted(b2.nodes)[2]
    b2.nodes[s2].sign("a1", 0, 1, b2.limit_of(s2, 0))
    cheat(b2, s2, 1, "a2")
    check("bind.cheater_burns", b2.burn_node(lab2.roster, s2) is not None)

    lab3, b3 = board(seats=120, tiers=True, auction_pool_limits=True, key_rotation=False)
    R3 = lab3.roster
    lay = R3.tier_pools.layout(R3, b3.epoch)
    npools = sum(len(v) for v in lay["pools"].values())
    c3 = b3.new_round(q)
    check("tiers.rows_equal_pools", c3.pooled and len(c3.limits) == npools and npools >= 3,
          dict(pools=npools, rows=sorted(c3.limits)))
    check("tiers.node_reads_its_layout_pool",
          all(b3.nodes[n].pool == seat_pool(R3, n, b3.epoch) for n in b3.nodes))
    nopool = [n for n in b3.nodes if b3.nodes[n].pool is None]
    if nopool:
        try:
            b3.nodes[nopool[0]].sign("np", 0, 1, 1)
            np_ok = False
        except Refused:
            np_ok = True
        check("tiers.seat_in_no_pool_signs_nothing", np_ok, dict(seats_in_no_pool=len(nopool)))
    else:
        check("tiers.every_seat_in_a_pool", True, dict(seats=len(b3.nodes)))
    nodes = [f"n{i}" for i in range(14)]
    bx = LimitBoard(nodes, 1_000, signers=10, jury=12, pools={n: (None if n == "n0" else ONE_POOL) for n in nodes})
    bx.new_round(q)
    try:
        bx.nodes["n0"].sign("np", 0, 1, 1)
        np_ok = False
    except Refused:
        np_ok = True
    check("nopool.node_in_no_pool_signs_nothing", np_ok and bx.nodes["n1"].room(0) > 0)
    try:
        LimitBoard(nodes, 1_000, signers=10, jury=12, pools={"n1": ONE_POOL})
        miss = False
    except ValueError:
        miss = True
    check("nopool.pools_must_name_every_node", miss)

    lab4, _ = board(seats=120, tiers=True, auction_pool_limits=True, key_rotation=False)
    R4 = lab4.roster
    e4 = R4.current()
    seats4 = sorted(R4.epochs[e4])
    pools4 = {s_: seat_pool(R4, s_, e4) for s_ in seats4}
    names = sorted({p for p in pools4.values() if p is not None})
    caps = {p: (10_000 if i == 0 else 40_000) for i, p in enumerate(names)}
    keys = {s_: lab4.net.checkers[s_].sk for s_ in seats4}
    b4 = LimitBoard(seats4, 10_000, signers=lab4.P.n, jury=lab4.P.m, keys=keys, pools=pools4, pool_caps=caps)
    b4.epoch, b4.pool_epoch = e4, e4
    for lim in b4.nodes.values():
        lim.epoch = e4
    c4 = b4.new_round(q)
    lo, hi = names[0], names[1]
    check("caps.rows_differ_by_pool", c4.limits[lo][0] < c4.limits[hi][0], dict(lo=c4.limits[lo][0], hi=c4.limits[hi][0]))
    nh = next(n for n in seats4 if pools4[n] == hi)
    b4.nodes[nh].sign("h1", 0, 1, c4.limits[lo][0] + 1)
    ev = b4.evidence(nh, epochs=True)
    from ecash2.fxlimit import overlimit_evidence
    from nacl.signing import VerifyKey
    vk = {e4: VerifyKey(bytes(R4.key(e4, nh)))}
    check("caps.read_on_own_pool_no_burn", burn_overlimit(R4, c4, b4.auction.vks, nh, ev, e4) is None
          and R4.stake.get(nh) > 0)
    check("caps.wrong_pool_row_would_convict", overlimit_evidence(c4, b4.auction.vks, nh, vk, ev, pool=lo) == 0,
          "control: burn_overlimit never takes the pool from the presenter")
    rpre = [overlimit_evidence(c4, b4.auction.vks, nh, vk, ev, pool=hi)]
    check("caps.own_row_holds", rpre == [None])

    lab5, b5 = board(seats=120, tiers=True, auction_pool_limits=True, key_rotation=False)
    b5.new_round(q)
    e_old = b5.pool_epoch
    pool_before = {n: b5.nodes[n].pool for n in b5.nodes}
    R5 = lab5.roster
    R5.new_epoch({c.seat: c.vk for c in lab5.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab5.checkers},
                 lab5.P.fixes["proof_of_possession"], lab5.P.fixes["tombstone"], lab5.P.fixes["bls_key_unique"],
                 lab5.P.fixes["sign_key_unique"])
    b5.rekey(lab5)
    check("rotate.round_keeps_its_pools", {n: b5.nodes[n].pool for n in b5.nodes} == pool_before and
          b5.pool_epoch == e_old)
    c5 = b5.new_round(q)
    check("rotate.next_round_new_layout", c5.pool_epoch == R5.current() and
          all(b5.nodes[n].pool == seat_pool(R5, n, R5.current()) for n in b5.nodes),
          dict(old=e_old, new=c5.pool_epoch))

    lab6 = Lab(default_params(), seats=300, seed=3, stake=200 * D)
    b6 = LimitBoard.from_lab(lab6, lab6.P.counter_cap_usd, signers=lab6.P.n, jury=lab6.P.m)
    c6 = b6.new_round(q)
    lab7 = Lab(Params(**seed_preset("intro126", auction_pool_limits=False)), seats=300, seed=3, stake=200 * D)
    b7 = LimitBoard.from_lab(lab7, lab7.P.counter_cap_usd, signers=lab7.P.n, jury=lab7.P.m)
    c7 = b7.new_round(q)
    check("intro126.pooled_one_row", b6.pooled and c6.pooled and len(c6.limits) == 1 and len(c7.limits) == 300,
          dict(rows_on=len(c6.limits), rows_off=len(c7.limits)))

    row6 = next(iter(c6.limits.values())) if len(c6.limits) == 1 else None
    check("intro126.same_figure", row6 == tuple(limits_in_currencies(b7.limit_usd, q)), list(c6.limits))

    d = Desk(lab6)
    ok_desk = getattr(d.counter, "limits", None) is not None and d.counter.limits.pooled
    check("intro126.desk_counter_pooled", ok_desk)

    n_ok = sum(r["pass"] for r in RES)
    secs = round(time.time() - t0, 1)
    print(f"{n_ok}/{len(RES)} pass, {secs} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": n_ok, "of": len(RES), "seconds": secs, "basis": "MEASURED, 2-core cloud container",
               "checks": RES}, open(OUT, "w"), indent=1)
    sys.exit(0 if n_ok == len(RES) else 1)

if __name__ == "__main__":
    main()
