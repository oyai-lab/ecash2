import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Refused, default_params, seed_preset
from ecash2.desk import Desk
from ecash2.exchange import ref_prices, units
from ecash2.fxlimit import AuctionConsensus, LimitBoard, cert_ok

D = 10**6
RES = []
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "auction_drawn_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refused(**kw):
    try:
        Params(**kw)
        return None
    except ValueError as e:
        return str(e)

def lab_(**kw):
    P = Params(n=10, m=12, v=6, u=5, slash_hold=True, key_rotation=True, funded_counter=True, counter_limits=True,
               **kw)
    return Lab(P, seats=30, seed=5, stake=200 * D)

def main():
    t0 = time.time()

    check("off_in_Params", Params().auction_drawn is False)
    check("on_in_intro126", default_params().auction_drawn is True and default_params().auction_size == 128)
    check("earlier_intro126", Params(**seed_preset("intro126", auction_drawn=False)).auction_drawn is False)
    check("refuses_without_counter_limits", "needs counter_limits" in (refused(auction_drawn=True) or ""),
          refused(auction_drawn=True))
    check("refuses_bad_size", "at least 4" in (refused(auction_size=2) or ""))

    lab = lab_(auction_drawn=True, auction_size=13)
    R = lab.roster
    b = Desk(lab).counter.limits
    a = b.auction
    mem = sorted(a.keys)
    check("on.members_are_roster_seats", len(mem) == 13 and set(mem) <= set(R.epochs[0]) and a.epoch == 0,
          (len(mem), a.epoch))
    check("on.members_sign_with_roster_keys", all(a.vks[m].encode() == R.key(0, m).encode() for m in mem))
    again = AuctionConsensus.drawn(lab, 0, 13)
    check("on.same_draw_for_every_node", sorted(again.keys) == mem)
    whole = AuctionConsensus.drawn(lab, 0, 128)
    check("on.small_roster_gives_every_seat", sorted(whole.keys) == sorted(R.epochs[0]))
    q = units(ref_prices())
    b.new_round(q)
    check("on.round_cert_by_the_drawn_committee", cert_ok(b.cert, a.vks) and
          all(n.cert is b.cert for n in b.nodes.values()))
    lab_cert = AuctionConsensus(7).issue(99, q, list(b.nodes), b.limit_usd)
    try:
        b.nodes[mem[0]].install(lab_cert)
        check("on.lab_keys_cert_refused", False, "installed")
    except Refused as e:
        check("on.lab_keys_cert_refused", "auction consensus" in str(e), e)
    seats = sorted(R.epochs[0])
    sig = b.sign(seats[:12], 0, 1, 1_000)
    check("on.nodes_sign_within_limits", sig[2] is True and len(sig[1]) == 10, len(sig[1]))

    old_cert = b.cert
    lab.tick()
    e = b.rekey(lab)
    a1 = b.auction
    check("epoch.drawn_afresh", e == 1 and a1.epoch == 1 and a1 is not a and
          all(a1.vks[m].encode() == R.key(1, m).encode() for m in a1.keys) and sorted(a1.keys) ==
          sorted(AuctionConsensus.drawn(lab, 1, 13).keys), (e, a1.epoch))
    check("epoch.round_cert_stays", all(n.cert is old_cert for n in b.nodes.values()))
    b.new_round(q)
    check("epoch.next_round_by_new_committee", cert_ok(b.cert, a1.vks) and not cert_ok(b.cert, a.vks)
          and all(n.cert is b.cert for n in b.nodes.values()))
    stale = a.issue(b.round + 1, q, list(b.nodes), b.limit_usd)
    try:
        b.nodes[seats[0]].install(stale)
        check("epoch.old_committee_cert_refused", False, "installed")
    except Refused as e:
        check("epoch.old_committee_cert_refused", "auction consensus" in str(e), e)

    lo = lab_()
    bo = Desk(lo).counter.limits
    check("off.lab_committee", sorted(bo.auction.keys) == [f"auc{i}" for i in range(7)] and bo.auction.epoch is None)
    lo.tick()
    bo.rekey(lo)
    check("off.rekey_keeps_lab_committee", sorted(bo.auction.keys) == [f"auc{i}" for i in range(7)])

    import statistics
    bd = LimitBoard.from_lab(lab_(auction_drawn=True, auction_size=30), 50, signers=10, jury=12)
    tt = {True: [], False: []}
    for _ in range(15):
        for drawn, bb in ((False, bo), (True, bd)):
            t = time.perf_counter()
            bb.new_round(q)
            tt[drawn].append((time.perf_counter() - t) * 1000)
    on, off = statistics.median(tt[True]), statistics.median(tt[False])
    RES.append({"timing": {"round_cert_ms_drawn_30": round(on, 2), "round_cert_ms_lab_7": round(off, 2),
                           "per_signature_check_ms": round((on - off) / (30 - 7) / 30, 4), "rounds": 15,
                           "basis": "MEASURED, 2-core lab"}})
    print(f"timing: one round's certificate, drawn 30 {on:.1f} ms, lab 7 {off:.1f} ms (30 nodes check it)")
    RES.append({"seconds": round(time.time() - t0, 1)})

if __name__ == "__main__":
    main()
    n = sum(1 for x in RES if x.get("pass"))
    m = sum(1 for x in RES if "pass" in x)
    print(f"{n} of {m} pass")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "pass": n, "of": m, "basis": "MEASURED, 2-core lab"}, open(OUT, "w"), indent=1)
    sys.exit(0 if n == m else 1)
