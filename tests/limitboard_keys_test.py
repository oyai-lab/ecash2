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

def lab_(hold=True):
    return Lab(Params(n=10, m=12, v=6, u=5, slash_hold=hold), seats=30, seed=5, stake=200 * D)

def cheat(board, seat, factor=10):

    lim = board.nodes[seat]
    lim.cert = dataclasses.replace(board.cert, limits={**board.cert.limits,
                                                      seat: tuple(x * factor for x in board.cert.limits[seat])})

def main():
    q = units(ref_prices())
    lab = lab_()
    R, h = lab.roster, lab.roster.hold
    board = LimitBoard.from_lab(lab, cap_usd=50, signers=6, jury=8, consensus=AuctionConsensus(4))
    board.new_round(q)
    seats = sorted(R.epochs[0])
    check("1 every limiter signs with its seat's roster key",
          board.epoch == 0 and all(board.nodes[s].vk.encode() == R.key(0, s).encode() for s in seats), len(seats))

    jury = seats[:8]
    L = board.cert.limits[jury[0]][0]
    amt = L // 3
    for _ in range(2):
        board.sign(jury, 0, 1, amt)
    check("2 honest seats within their limits: their own signatures burn nothing",
          all(burn_overlimit(R, board.cert, board.auction.vks, s, board.evidence(s), 0) is None for s in jury[:6])
          and not (set(jury) & set(R.tombstoned)))

    bad = jury[0]
    cheat(board, bad)
    for _ in range(3):
        board.sign(jury, 0, 1, amt)
    ev = board.evidence(bad)
    total = sum(a for _, sell, _, a, _ in ev if sell == 0)
    check("3 the cheating seat signed past its certified limit, through the board", total > L, f"{total} > {L}")
    k = R.bond_key[bad]
    rec = burn_overlimit(R, board.cert, board.auction.vks, bad, ev, 0)
    d = h.deposit_of(bad, k)
    check("4 burn_overlimit fires on the board's own signatures: whole stake burned, in the Hold, no vote",
          rec is not None and rec["burned"] == 200 * D and d["state"] == "burned" and bad in R.tombstoned, rec)
    honest = jury[1]
    check("5 an honest seat that signed the same conversions is not convicted",
          burn_overlimit(R, board.cert, board.auction.vks, honest, board.evidence(honest), 0) is None
          and honest not in R.tombstoned, sum(e[3] for e in board.evidence(honest)))

    lab2 = lab_()
    old = LimitBoard(sorted(lab2.roster.epochs[0]), cap_usd=50, signers=6, jury=8, consensus=AuctionConsensus(4))
    old.new_round(q)
    j2 = sorted(lab2.roster.epochs[0])[:8]
    cheat(old, j2[0])
    for _ in range(5):
        old.sign(j2, 0, 1, amt)
    ev2 = old.evidence(j2[0])
    check("6 without keys (as first built): over-limit signatures exist but burn nothing",
          sum(e[3] for e in ev2) > L and burn_overlimit(lab2.roster, old.cert, old.auction.vks, j2[0], ev2, 0) is None
          and j2[0] not in lab2.roster.tombstoned)

    try:
        LimitBoard(seats, cap_usd=50, signers=6, jury=8, keys={seats[0]: lab.net.checkers[seats[0]].sk})
        ok = False
    except ValueError:
        ok = True
    check("7 keys that do not name every node are refused", ok)

    board.new_round(q)
    check("8 a new round clears each limiter's log", all(board.evidence(s) == [] for s in seats))

    lab3 = lab_(hold=False)
    b3 = LimitBoard.from_lab(lab3, cap_usd=50, signers=6, jury=8, consensus=AuctionConsensus(4))
    b3.new_round(q)
    j3 = sorted(lab3.roster.epochs[0])[:8]
    cheat(b3, j3[0])
    for _ in range(5):
        b3.sign(j3, 0, 1, amt)
    rec3 = burn_overlimit(lab3.roster, b3.cert, b3.auction.vks, j3[0], b3.evidence(j3[0]), 0)
    check("9 slash_hold off: the burn runs as core.burn always has", lab3.roster.hold is None and rec3
          and rec3["burned"] == 200 * D and j3[0] in lab3.roster.tombstoned)

    ok = all(o["pass"] for o in OUT)
    print(f"{sum(o['pass'] for o in OUT)}/{len(OUT)} in {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "limitboard_keys_test.json"), "w") as f:
        json.dump({"checks": OUT, "seconds": round(time.time() - T0, 2)}, f, indent=1)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
