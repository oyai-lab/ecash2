import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import Lab, Params
from ecash2.exchange import units, ref_prices
from ecash2.fxlimit import AuctionConsensus, NodeLimiter, burn_overlimit, conversion_msg

OUT, T0, D = [], time.time(), 1_000_000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)
    return bool(ok)

def setup(hold=True):
    lab = Lab(Params(n=10, m=12, v=6, u=5, slash_hold=hold), seats=30, seed=5, stake=200 * D)
    q = units(ref_prices())
    ac = AuctionConsensus()
    seats = sorted(lab.roster.epochs[0])
    cert = ac.issue(1, q, seats, 100)
    return lab, ac, cert

def signed(lab, cert, seat, n, amount, sk=None):

    sk = sk or lab.net.checkers[seat].sk
    return [(f"c{i}", 0, 1, amount, sk.sign(conversion_msg(cert.round, seat, f"c{i}", 0, 1, amount)).signature)
            for i in range(n)]

def main():
    lab, ac, cert = setup()
    R, h, s = lab.roster, lab.roster.hold, "s00003"
    check("1 the seat's conversion key is its roster key",
          R.key(0, s).encode() == lab.net.checkers[s].sk.verify_key.encode())
    lim = cert.limits[s][0]
    over = signed(lab, cert, s, 2, lim // 2 + 1)
    within = signed(lab, cert, s, 2, lim // 2)
    check("2 within its limit: nothing burns", burn_overlimit(R, cert, ac.vks, s, within, 0) is None
          and h.deposit_of(s, R.bond_key[s])["state"] == "held")
    k_before = R.bond_key[s]
    rec = burn_overlimit(R, cert, ac.vks, s, over, 0)
    d = h.deposit_of(s, k_before)
    check("3 past its limit: the whole stake burns, in the Hold, with no vote",
          rec is not None and rec["burned"] == 200 * D and d["state"] == "burned" and h.pool == 200 * D, rec)
    check("4 the seat is tombstoned", s in R.tombstoned)
    check("5 evidence again burns nothing more", (burn_overlimit(R, cert, ac.vks, s, over, 0) or {}).get("burned", 0) == 0
          and h.pool == 200 * D)

    t = "s00004"
    forged = signed(lab, cert, t, 2, lim // 2 + 1, sk=lab.net.checkers["s00005"].sk)
    check("6 signatures under another seat's key convict no one", burn_overlimit(R, cert, ac.vks, t, forged, 0) is None
          and t not in R.tombstoned)
    other = AuctionConsensus()
    fake = other.issue(1, cert.prices, [t], 1)
    check("7 a certificate the auction consensus did not sign convicts no one",
          burn_overlimit(R, fake, ac.vks, t, signed(lab, fake, t, 1, 2), 0) is None and t not in R.tombstoned)
    check("8 an epoch that does not exist convicts no one",
          burn_overlimit(R, cert, ac.vks, t, signed(lab, cert, t, 2, lim // 2 + 1), 99) is None)
    check("9 a seat the roster never had convicts no one",
          burn_overlimit(R, cert, ac.vks, "nobody", over, 0) is None)
    dup = signed(lab, cert, t, 1, lim // 2 + 1) * 2
    check("10 one conversion counted twice is not evidence", burn_overlimit(R, cert, ac.vks, t, dup, 0) is None)

    lab2, ac2, cert2 = setup(hold=False)
    R2 = lab2.roster
    rec2 = burn_overlimit(R2, cert2, ac2.vks, s, signed(lab2, cert2, s, 2, cert2.limits[s][0] // 2 + 1), 0)
    check("11 slash_hold off: the burn runs as core.burn always has", R2.hold is None and rec2 and
          rec2["burned"] == 200 * D and s in R2.tombstoned)

    hs = "s00006"
    lim_node = NodeLimiter(hs, ac.vks, sk=lab.net.checkers[hs].sk)
    lim_node.install(cert)
    honest = []
    for i in range(4):
        try:
            honest.append((f"h{i}", 0, 1, lim // 3, lim_node.sign(f"h{i}", 0, 1, lim // 3)))
        except Exception:
            pass
    check("12 an honest limiter's own signatures never make evidence",
          len(honest) == 3 and burn_overlimit(R, cert, ac.vks, hs, honest, 0) is None and hs not in R.tombstoned, len(honest))

    ok = all(o["pass"] for o in OUT)
    print(f"{sum(o['pass'] for o in OUT)}/{len(OUT)} in {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "overlimit_burn_test.json"), "w") as f:
        json.dump({"checks": OUT, "seconds": round(time.time() - T0, 2)}, f, indent=1)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
