import dataclasses, json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Lab, Params
from ecash2.exchange import units, ref_prices
from ecash2.fxlimit import AuctionConsensus, LimitBoard, burn_overlimit

OUT, T0, D = [], time.time(), 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)
    return bool(ok)

def lab_():
    return Lab(Params(n=10, m=12, v=6, u=5, slash_hold=True, key_rotation=True), seats=30, seed=5, stake=200 * D)

def cheat(board, seat, factor=10):
    lim = board.nodes[seat]
    lim.cert = dataclasses.replace(board.cert, limits={**board.cert.limits,
                                                      seat: tuple(x * factor for x in board.cert.limits[seat])})

def main():
    q = units(ref_prices())
    lab = lab_()
    R = lab.roster
    board = LimitBoard.from_lab(lab, cap_usd=50, signers=6, jury=8, consensus=AuctionConsensus(4))
    board.new_round(q)
    seats = sorted(R.epochs[0])
    jury, bad, honest = seats[:8], seats[0], seats[1]
    L = board.cert.limits[bad][0]
    amt = L * 2 // 5
    cheat(board, bad)
    for _ in range(2):
        board.sign(jury, 0, 1, amt)
    used_before = board.nodes[honest].used[0]

    lab.tick()
    e = board.rekey(lab)
    check("1 rekey: every limiter now signs with its seat's epoch-1 roster key, and the old key differs",
          e == 1 and all(board.nodes[s].vk.encode() == R.key(1, s).encode()
                         and R.key(0, s).encode() != R.key(1, s).encode() for s in seats), e)
    check("2 the round's counts stay across the rotation", board.nodes[honest].used[0] == used_before, used_before)

    for _ in range(2):
        board.sign(jury, 0, 1, amt)
    ev = board.evidence(bad, epochs=True)
    eps = [x[5] for x in ev]
    total = sum(x[3] for x in ev)
    old = [x[:5] for x in ev if x[5] == 0]
    new = [x[:5] for x in ev if x[5] == 1]
    check("3 the excess is split: under each key alone the seat is within its limit, together past it",
          eps == [0, 0, 1, 1] and sum(x[3] for x in old) <= L and sum(x[3] for x in new) <= L and total > L,
          f"{eps}; {total} > {L}")

    check("4 control, as before: five-part items under one epoch's key burn nothing (old half, new half, or all)",
          burn_overlimit(R, board.cert, board.auction.vks, bad, old, 0) is None
          and burn_overlimit(R, board.cert, board.auction.vks, bad, new, 1) is None
          and burn_overlimit(R, board.cert, board.auction.vks, bad, [x[:5] for x in ev], 1) is None
          and bad not in R.tombstoned)

    check("5 an honest seat that signed the same conversions across the rotation is not convicted",
          burn_overlimit(R, board.cert, board.auction.vks, honest, board.evidence(honest, epochs=True), 1) is None
          and honest not in R.tombstoned, sum(x[3] for x in board.evidence(honest)))

    forged = [x if x[5] == 0 else (*x[:5], 0) for x in ev]
    check("6 a signature named under the wrong epoch does not verify: no burn",
          burn_overlimit(R, board.cert, board.auction.vks, bad, forged, 1) is None and bad not in R.tombstoned)

    other = [(*x[:4], y[4], x[5]) for x, y in zip(ev, board.evidence(honest, epochs=True))]
    check("7 another seat's signatures cannot convict the cheat (no framing across epochs)",
          burn_overlimit(R, board.cert, board.auction.vks, bad, other, 1) is None and bad not in R.tombstoned)

    k1 = R.bond_key[bad]
    rec = burn_overlimit(R, board.cert, board.auction.vks, bad, ev, 1)
    check("8 six-part evidence across the rotation burns the cheat's stake, no vote, seat tombstoned",
          rec is not None and rec["burned"] == 200 * D and bad in R.tombstoned
          and R.hold.deposit_of(bad, k1)["state"] == "burned", rec)

    lab2 = lab_()
    b2 = LimitBoard.from_lab(lab2, cap_usd=50, signers=6, jury=8, consensus=AuctionConsensus(4))
    b2.new_round(q)
    lab2.tick()
    gone = sorted(lab2.roster.epochs[0])[0]
    lab2.roster.epochs[1] = {s: k for s, k in lab2.roster.epochs[1].items() if s != gone}
    b2.rekey(lab2)
    j2 = sorted(lab2.roster.epochs[0])[:8]
    _, sigs, _ = b2.sign(j2, 0, 1, 1)
    check("9 a seat with no place in the new epoch signs no more this round", gone not in sigs and len(sigs) == 6,
          sorted(sigs))

    ok = all(o["pass"] for o in OUT)
    print(f"{sum(o['pass'] for o in OUT)}/{len(OUT)} in {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "limitboard_rotation_test.json"), "w") as f:
        json.dump({"checks": OUT, "seconds": round(time.time() - T0, 2)}, f, indent=1)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
