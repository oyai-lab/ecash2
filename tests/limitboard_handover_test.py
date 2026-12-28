import dataclasses, json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Lab, Params
from ecash2.exchange import units, ref_prices
from ecash2.fxlimit import (AuctionConsensus, LimitBoard, NodeLimiter, burn_overlimit,
                            conversion_msg, holder_chain)

OUT, T0, D = [], time.time(), 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)
    return bool(ok)

def setup():
    lab = Lab(Params(n=10, m=12, v=6, u=5, slash_hold=True, key_rotation=True), seats=30, seed=5, stake=200 * D)
    board = LimitBoard.from_lab(lab, cap_usd=50, signers=6, jury=8, consensus=AuctionConsensus(4))
    board.new_round(units(ref_prices()))
    s = sorted(lab.roster.epochs[0])[1]
    L = board.cert.limits[s][0]
    return lab, board, s, L, L * 3 // 5

def clean(R, s):
    return s not in R.tombstoned and not R.burned_bonds and R.stake.get(s, 0) > 0

def handover_own_counts():
    lab, board, s, L, amt = setup()
    R = lab.roster
    sig0 = board.nodes[s].sign("a1", 0, 1, amt)
    lab.eject([s])
    e = R.current()
    own = NodeLimiter(s, board.auction.vks, sk=lab.net.checkers[s].sk)
    own.epoch = e
    own.install(board.cert)
    sig1 = own.sign("a2", 0, 1, amt)
    return lab, board, s, L, amt, e, [("a1", 0, 1, amt, sig0, 0), ("a2", 0, 1, amt, sig1, e)]

def main():
    lab, board, s, L, amt, e, items = handover_own_counts()
    R = lab.roster
    check("H0 setup: two holders of one seat, different keys, each within the limit, together past it",
          R.epochs[0][s] != R.epochs[e][s] and amt <= L < 2 * amt and
          R.epochs[0][s] not in holder_chain(R, s, e), f"{amt} + {amt} against {L}")
    rec = burn_overlimit(R, board.cert, board.auction.vks, s, items, e)
    check("H1 two honest holders, new holder named: no burn (was a frame, model 37 A1)", rec is None and clean(R, s))
    rec = burn_overlimit(R, board.cert, board.auction.vks, s, items, 0)
    check("H2 two honest holders, old holder named: no burn of the past bond (model 37 A2)",
          rec is None and clean(R, s))

    lab, board, s, L, amt = setup()
    R = lab.roster
    old_sk = lab.net.checkers[s].sk
    sigc = old_sk.sign(conversion_msg(board.cert.round, s, "c1", 0, 1, amt)).signature
    lab.eject([s])
    e = board.rekey(lab)
    board.nodes[s].sign("c2", 0, 1, amt)
    mix = [("c1", 0, 1, amt, sigc, 0)] + board.evidence(s, epochs=True)
    r1 = burn_overlimit(R, board.cert, board.auction.vks, s, mix, e)
    r0 = burn_overlimit(R, board.cert, board.auction.vks, s, mix, 0)
    check("H3 corrupt old holder plus honest new holder: the honest new holder is not burned (model 37 C)",
          r1 is None and r0 is None and clean(R, s))

    lab, board, s, L, amt = setup()
    R = lab.roster
    old_sk = lab.net.checkers[s].sk
    own = [(f"o{i}", 0, 1, amt, old_sk.sign(conversion_msg(board.cert.round, s, f"o{i}", 0, 1, amt)).signature, 0)
           for i in range(2)]
    lab.eject([s])
    e = R.current()
    stake_new = R.stake.get(s)
    rec = burn_overlimit(R, board.cert, board.auction.vks, s, own, 0)
    check("H4 a corrupt old holder's own excess still burns its past bond; the new holder keeps stake and seat",
          rec is not None and rec["burned"] > 0 and s not in R.tombstoned and R.stake.get(s) == stake_new, rec)

    lab, board, s, L, amt = setup()
    R = lab.roster
    cert = board.cert
    board.nodes[s].cert = dataclasses.replace(cert, limits={**cert.limits, s: tuple(x * 10 for x in cert.limits[s])})
    board.nodes[s].sign("e1", 0, 1, amt)
    lab.tick()
    e = board.rekey(lab)
    board.nodes[s].sign("e2", 0, 1, amt)
    ch = holder_chain(R, s, e)
    rec = burn_overlimit(R, board.cert, board.auction.vks, s, board.evidence(s, epochs=True), e)
    check("H5 one holder's excess split across its own rotation still burns it (item 9 kept)",
          rec is not None and s in R.tombstoned and R.epochs[0][s] in ch, rec)

    ok = all(o["pass"] for o in OUT)
    print(f"{sum(o['pass'] for o in OUT)}/{len(OUT)} in {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    json.dump({"checks": OUT, "seconds": round(time.time() - T0, 2)},
              open(os.path.join(R0, "results", "limitboard_handover_test.json"), "w"), indent=1)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
