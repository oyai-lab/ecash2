import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2 import core
from ecash2.core import H, Params, Roster, Refused, head_seed, signer_places, verifier_places

OUT, T0 = [], time.time()
N = int(sys.argv[1]) if len(sys.argv) > 1 else 3000

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def keyhex():
    return os.urandom(32).hex()

def world(P):
    R = Roster()
    honest = {f"h{i:05d}": keyhex() for i in range(N)}
    R.new_epoch(honest, require_pop=False)
    beacon = os.urandom(32).hex()
    R.beacons[beacon] = "acct-A"
    R.beacon_info[beacon] = (R.current(), "00")
    return R, honest, beacon

def grind(seed, honest, need, tag="signers"):

    floor = min(H(tag, seed, s) for s in honest)
    names, tries = [], 0
    while len(names) < need:
        tries += 1
        nm = f"x{tries:08d}"
        if H(tag, seed, nm) < floor:
            names.append(nm)
    return names, tries

def run(seat_lot):
    P = Params(n=50, m=54, v=17, u=15)
    P.seat_lot = seat_lot
    R, honest, beacon = world(P)
    head = {"account": "acct-A", "index": 4321, "beacon": beacon, "epoch": 1, "genesis": False}
    seed = head_seed(P, head)
    bad, tries = grind(seed, honest, P.m + P.v)
    R.new_epoch(dict(honest, **{b: keyhex() for b in bad}), require_pop=False)
    sig, ver = signer_places(P, R, head), verifier_places(P, R, head)
    return R, honest, bad, tries, sig, ver, P, beacon

R, honest, bad, tries, sig, ver, P, beacon = run(False)
ns, nv = sum(s in bad for s in sig), sum(s in bad for s in ver)
check("off: names ground after the beacon fill the slot's signers and checkers",
      ns == P.m and nv == P.v, f"{ns} of {P.m} signers, {nv} of {P.v} checkers; {tries:,} hashes for {len(bad)} names "
                               f"against {N:,} honest seats (MEASURED)")
check("off: control, the same slot drawn from the honest pool alone holds none of them",
      not set(signer_places(P, R, dict({"account": "acct-A", "index": 4321, "beacon": beacon, "epoch": 0}))) & set(bad))

R, honest, bad, tries, sig, ver, P, beacon = run(True)
ns, nv = sum(s in bad for s in sig), sum(s in bad for s in ver)
check("on: names ground after the beacon get no place", ns == 0 and nv == 0, f"{ns} signers, {nv} checkers")

P = Params(n=50, m=54, v=17, u=15); P.seat_lot = True
R = Roster()
honest = {f"h{i:05d}": keyhex() for i in range(N)}
k = N // 10
attacker = {f"x{i:05d}": keyhex() for i in range(k)}
R.new_epoch(dict(honest, **attacker), require_pop=False)
beacon = os.urandom(32).hex(); R.beacon_info[beacon] = (0, "00")
tot, worst = 0, 0
for idx in range(200):
    head = {"account": "acct-B", "index": idx, "beacon": beacon, "epoch": 0}
    c = sum(s in attacker for s in signer_places(P, R, head))
    tot += c; worst = max(worst, c)
share = tot / (200 * P.m)
check("on: an attacker with a tenth of the seats gets about a tenth of the places, slot by slot",
      0.07 < share < 0.13 and worst < P.n, f"mean share {share:.3f} over 200 slots, most in one slot {worst} of {P.m}")

s0 = next(iter(honest)); lot0 = R.seat_lot[s0]
R.new_epoch(dict(honest, **{s0: keyhex()}), require_pop=False)
check("on: a seat's number is never redrawn", R.seat_lot[s0] == lot0 and R.lot_epoch[s0] == 0)

P2 = Params(n=50, m=54, v=17, u=15); P2.seat_lot = True
R2 = Roster(); R2.new_epoch({f"h{i}": keyhex() for i in range(40)}, require_pop=False)
b2 = os.urandom(32).hex(); R2.beacon_info[b2] = (0, "00")
R2.new_epoch({f"h{i}": keyhex() for i in range(200)}, require_pop=False)
try:
    signer_places(P2, R2, {"account": "acct-C", "index": 0, "beacon": b2, "epoch": 1}); ok = False
except Refused as x:
    ok = "too few seats" in str(x)
check("on: a pool too small before the beacon is refused", ok)

try:
    signer_places(P2, R2, {"account": "acct-C", "index": 0, "beacon": "ff" * 32, "epoch": 1}); ok = False
except Refused:
    ok = True
check("on: a head whose beacon is unknown is refused", ok)

from ecash2.core import wire_verifier_places
from math import comb

def wire_case(seat_lot):
    P = Params(n=50, m=54, v=17, u=15); P.seat_lot = seat_lot
    R = Roster()
    honest = {f"h{i:05d}": keyhex() for i in range(N)}
    R.new_epoch(honest, require_pop=False)
    w = {"rail": "fedwire", "ext_id": "W000123457", "payee": "acct-D", "amount": 100, "epoch": 1}
    bad, tries = grind(H("wire", w["rail"], w["ext_id"]), honest, P.v, tag="wire-verifiers")
    R.new_epoch(dict(honest, **{b: keyhex() for b in bad}), require_pop=False)
    return sum(s in bad for s in wire_verifier_places(P, R, w)), tries, P

nb, tries, P = wire_case(False)
check("wire, off: names ground against a foreseen wire id take every checker place",
      nb == P.v, f"{nb} of {P.v} checkers; {tries:,} hashes for {P.v} names (MEASURED)")
nb, tries, P = wire_case(True)
check("wire, on: the same names, numbered by lot, get about their share", nb <= 3,
      f"{nb} of {P.v} checkers for {P.v} seats among {N + P.v:,}")

P = Params(n=50, m=54, v=17, u=15); P.seat_lot = True
R = Roster()
pool = {f"h{i:05d}": keyhex() for i in range(N)}
rot = set(list(pool)[: N // 3])
R.new_epoch(pool, require_pop=False)
K = 400
counts = [sum(s in rot for s in wire_verifier_places(P, R, {"rail": "fedwire", "ext_id": f"G{j:07d}", "epoch": 0}))
          for j in range(K)]
p3 = (N // 3) / N
tail = sum(comb(17, k) * p3 ** k * (1 - p3) ** (17 - k) for k in range(15, 18))
check("wire, on: an id still draws a fresh ranking (rotten share over ids about a third)",
      0.29 < sum(counts) / (K * 17) < 0.38,
      f"mean {sum(counts) / K:.2f} of 17 over {K} ids, most {max(counts)} (MEASURED); 15+ of 17 on 1 id in "
      f"{1 / tail:,.0f} (DERIVED); open, notes")

os.makedirs(os.path.join(R0, "results"), exist_ok=True)
json.dump({"honest_seats": N, "checks": OUT, "seconds": round(time.time() - T0, 1)},
          open(os.path.join(R0, "results", "seat_lot_test.json"), "w"), indent=1)
print(f"{sum(c['pass'] for c in OUT)} of {len(OUT)} pass, {time.time() - T0:.0f} s")
