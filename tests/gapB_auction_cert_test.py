import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Refused, default_params, seed_preset
from ecash2.desk import Desk
from ecash2.exchange import ref_prices, units
from ecash2.fxlimit import (burn_double_cert, burn_overlimit, cert_ok, conversion_msg,
                            double_cert_signers)

D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "auction_cert_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def board(**kw):
    P = Params(n=10, m=12, v=6, u=5, slash_hold=True, key_rotation=True, funded_counter=True, counter_limits=True,
               auction_drawn=True, auction_size=13, **kw)
    lab = Lab(P, seats=30, seed=5, stake=200 * D)
    return lab, Desk(lab).counter.limits

def two_certs(b, rotten_n):
    a = b.auction
    mem = sorted(a.keys)
    rot, hon = mem[:rotten_n], mem[rotten_n:]
    q = units(ref_prices())
    rnd = b.round + 1
    low = a.issue(rnd, q, list(b.nodes), b.limit_usd, signers=rot + hon[:4])
    high = a.issue(rnd, q, list(b.nodes), 2 * b.limit_usd, signers=rot + hon[4:8])
    return mem, rot, low, high

def frame(bind):

    kw = dict(auction_cert_bind=True) if bind else {}
    lab, b = board(**kw)
    R = lab.roster
    mem, rot, low, high = two_certs(b, 5)
    n0 = next(n for n in sorted(b.nodes) if n not in rot)
    b.nodes[n0].install(high)
    lim_low = low.limits[n0][0]
    b.nodes[n0].sign("c1", 0, 1, lim_low)
    b.nodes[n0].sign("c2", 0, 1, 1)
    ev = b.evidence(n0, epochs=True)
    stake0 = R.stake.get(n0)
    rec_low = burn_overlimit(R, low, b.auction.vks, n0, ev, b.epoch, bind=b.bind)
    rec_high = burn_overlimit(R, high, b.auction.vks, n0, ev, b.epoch, bind=b.bind)
    return dict(lab=lab, b=b, n0=n0, low=low, high=high, rot=rot, rec_low=rec_low, rec_high=rec_high, stake0=stake0,
                stake1=R.stake.get(n0), both=cert_ok(low, b.auction.vks) and cert_ok(high, b.auction.vks))

def main():
    t0 = time.time()

    check("off_in_Params", Params().auction_cert_bind is False and Params().auction_double_burn is False)
    dp = default_params()
    check("on_in_intro126", dp.auction_cert_bind is True and dp.auction_double_burn is True)
    e = Params(**seed_preset("intro126", auction_cert_bind=False, auction_double_burn=False))
    check("earlier_intro126", e.auction_cert_bind is False and e.auction_double_burn is False)
    check("bind_needs_counter_limits", "needs counter_limits" in (refused(auction_cert_bind=True) or ""))
    check("earlier_intro126_lab_committee_allowed", Params(**seed_preset("intro126", auction_drawn=False))
          .auction_double_burn is True)
    check("refuses_non_bool", "True or False" in (refused(auction_cert_bind=1) or ""))

    f = frame(bind=False)
    check("off.two_certificates_of_one_round_hold", f["both"] and f["low"].round == f["high"].round)
    check("off.FOUND_lower_certificate_burns_honest_node", f["rec_low"] is not None and f["stake1"] == 0,
          dict(stake_before=f["stake0"], after=f["stake1"]))

    g = frame(bind=True)
    b, n0 = g["b"], g["n0"]
    check("cert.board_binds", b.bind is True and b.nodes[n0].bind is True)
    check("cert.two_certificates_still_hold", g["both"])
    check("cert.lower_certificate_burns_no_one", g["rec_low"] is None and g["stake1"] == g["stake0"] > 0,
          dict(stake_before=g["stake0"], after=g["stake1"]))
    check("cert.installed_certificate_within_limit_burns_no_one", g["rec_high"] is None)
    ev = b.evidence(n0, epochs=True)
    cid, sell, buy, amt, sig, ep = ev[0]
    vk = g["lab"].roster.key(ep, n0)
    from nacl.signing import VerifyKey
    vk = VerifyKey(bytes(vk))
    named = conversion_msg(g["high"].round, n0, cid, sell, buy, amt, cert=g["high"].digest())
    vk.verify(named, sig)
    try:
        vk.verify(conversion_msg(g["high"].round, n0, cid, sell, buy, amt), sig)
        plain = True
    except Exception:
        plain = False
    check("cert.signature_names_the_certificate_only", not plain)

    lab, b = board(auction_cert_bind=True)
    R = lab.roster
    b.new_round(units(ref_prices()))
    s = sorted(b.nodes)[3]
    L = b.cert.limits[s][0]
    lim = b.nodes[s]
    lim.sign("x1", 0, 1, L)
    with lim.lock:
        sig = lim.sk.sign(conversion_msg(b.cert.round, s, "x2", 0, 1, 1, cert=b.cert.digest())).signature
        lim.log.append(("x2", 0, 1, 1, sig))
        lim.eps.append(lim.epoch)
    st0 = R.stake.get(s)
    rec = b.burn_node(R, s)
    check("cert.cheater_past_its_own_limit_burns", rec is not None and R.stake.get(s) == 0, dict(before=st0))
    other = sorted(b.nodes)[4]
    b.nodes[other].sign("y1", 0, 1, b.cert.limits[other][0])
    check("cert.honest_at_its_limit_not_burned", b.burn_node(R, other) is None and R.stake.get(other) > 0)
    try:
        lim2 = b.nodes[sorted(b.nodes)[5]]
        lim2.sign("z1", 0, 1, b.cert.limits[lim2.node][0] + 1)
        refused_past = False
    except Refused:
        refused_past = True
    check("cert.limiter_still_refuses_past_limit", refused_past)

    lab, b = board(auction_cert_bind=True, auction_double_burn=True)
    R = lab.roster
    mem, rot, low, high = two_certs(b, 5)
    ds = double_cert_signers(low, high, b.auction.vks)
    check("double.names_the_5_double_signers", ds == sorted(rot), ds)
    st = {m: R.stake.get(m) for m in mem}
    rec = b.burn_double(R, low, high)
    check("double.burns_them", rec is not None and all(R.stake.get(m) == 0 for m in rot), str(rec)[:200])
    hon = [m for m in mem if m not in rot]
    check("double.burns_no_honest_member", all(R.stake.get(m) == st[m] > 0 for m in hon))
    check("double.same_certificate_twice_convicts_no_one", double_cert_signers(low, low, b.auction.vks) == [])

    lab2, b2 = board(auction_double_burn=True, auction_cert_bind=True)
    a = b2.auction
    q = units(ref_prices())
    c1 = a.issue(1, q, list(b2.nodes), b2.limit_usd)
    c2 = a.issue(2, q, list(b2.nodes), 2 * b2.limit_usd)
    check("double.two_rounds_convict_no_one", double_cert_signers(c1, c2, a.vks) == [] and
          b2.burn_double(lab2.roster, c1, c2) is None)

    mem3, rot3, low3, high3 = two_certs(b2, 4)
    both = cert_ok(low3, a.vks) and cert_ok(high3, a.vks)
    st3 = {m: lab2.roster.stake.get(m) for m in rot3}
    check("double.control_4_signers_nothing_burns", not both and b2.burn_double(lab2.roster, low3, high3) is None
          and all(lab2.roster.stake.get(m) == st3[m] for m in rot3))

    from copy import deepcopy
    high4 = deepcopy(high)
    m0 = rot[0]
    high4.sigs[m0] = bytes(64)
    ds4 = double_cert_signers(low, high4, b.auction.vks)
    check("double.bad_signature_not_named", m0 not in ds4, ds4)

    lab5, b5 = board(auction_cert_bind=True)
    _, rot5, low5, high5 = two_certs(b5, 5)
    check("double.off_does_nothing", b5.burn_double(lab5.roster, low5, high5) is None and
          all(lab5.roster.stake.get(m) > 0 for m in rot5))

    from ecash2.fxlimit import AuctionConsensus
    lc = AuctionConsensus(7)
    k = sorted(lc.keys)
    l1 = lc.issue(1, q, list(b5.nodes), b5.limit_usd, signers=k[:5])
    l2 = lc.issue(1, q, list(b5.nodes), 2 * b5.limit_usd, signers=k[:3] + k[5:])
    check("double.lab_committee_names_no_seat", cert_ok(l1, lc.vks) and cert_ok(l2, lc.vks) and
          burn_double_cert(lab5.roster, l1, l2, lc.vks, 0) is None)

    from ecash2.fxlimit import LimitBoard
    lab6 = Lab(default_params(), seats=300, seed=3, stake=200 * D)
    b6 = LimitBoard.from_lab(lab6, lab6.P.counter_cap_usd, signers=lab6.P.n, jury=lab6.P.m)
    check("intro126.board_binds_and_double_burns", b6 is not None and b6.bind and b6.double_burn,
          (getattr(b6, "bind", None), getattr(b6, "double_burn", None)))

    n_ok = sum(r["pass"] for r in RES)
    secs = round(time.time() - t0, 1)
    print(f"{n_ok}/{len(RES)} pass, {secs} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": n_ok, "of": len(RES), "seconds": secs, "basis": "MEASURED, 2-core cloud container",
               "checks": RES}, open(OUT, "w"), indent=1)
    sys.exit(0 if n_ok == len(RES) else 1)

if __name__ == "__main__":
    main()
