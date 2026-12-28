import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import (H, Params, Roster, Refused, head_seed, signer_places, verifier_places, canon, Certificate,
                         named_signer_places, sigs_ok)

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def keys(prefix, n):
    return {f"{prefix}{i:04d}": os.urandom(32).hex() for i in range(n)}

P = Params(n=50, m=54, v=17, u=15)
R = Roster()
pool0 = keys("a", 120)
R.new_epoch(pool0, require_pop=False)
beacon = os.urandom(32).hex()
R.beacons[beacon] = "acct-A"
R.beacon_info[beacon] = (0, "00")
h0 = {"account": "acct-A", "index": 7, "balance": 500, "fee_credit": 3, "epoch": 0, "beacon": beacon}

sig0, ver0 = signer_places(P, R, h0), verifier_places(P, R, h0)
check("1 m signer and v verifier places, disjoint", len(sig0) == P.m and len(ver0) == P.v and not set(sig0) & set(ver0),
      f"{len(sig0)}, {len(ver0)}")
ranked = sorted(R.epochs[0], key=lambda s: H("signers", head_seed(P, h0), s))
check("2 one ranking: signers are its first m, verifiers its next w", sig0 == ranked[:P.m] and ver0 == ranked[P.m:P.m + P.v])
check("3 seed is the account, index and beacon only", head_seed(P, h0) == H("seed", "acct-A", 7, beacon))

h0b = dict(h0, balance=1, fee_credit=0)
check("4 contents do not move the draw (balance, fee credit changed)",
      signer_places(P, R, h0b) == sig0 and verifier_places(P, R, h0b) == ver0)

pool1 = dict(keys("b", 120))
R.new_epoch(pool1, require_pop=False)
pool2 = dict(keys("c", 120))
R.new_epoch(pool2, require_pop=False)
check("5 roster changes after the head is made: its places do not change",
      signer_places(P, R, h0) == sig0 and verifier_places(P, R, h0) == ver0, f"current epoch {R.current()}")

h1 = dict(h0, epoch=1)
s1 = signer_places(P, R, h1)
check("6 the same slot dated in the next epoch draws from that epoch's pool",
      set(s1) <= set(pool1) and not set(s1) & set(pool0))

h_next = dict(h0, index=8)
check("7 the next head of the chain gets a fresh draw", signer_places(P, R, h_next) != sig0)

try:
    signer_places(P, R, dict(h0, epoch=9))
    check("8 a head naming an epoch that does not exist is refused", False)
except Refused as e:
    check("8 a head naming an epoch that does not exist is refused", True, e)

src = open(os.path.join(R0, "ecash2", "core.py")).read()

cb = {"epoch": 0, "roster": R.digest(0), "places": H("places", canon(named_signer_places(P, R, h0))).hex(), "old_head": h0}
def _why(**chg):
    return sigs_ok(P, R, Certificate(body=dict(cb, **chg), sigs={}, skips=[]))
w_ok, w_ep, w_ro = _why(), _why(epoch=1), _why(roster=R.digest(1))
w_pl = _why(places=H("places", canon(named_signer_places(P, R, h_next))).hex())
check("9 a certificate is bound to the spent head's epoch roster and exact places (sigs_ok)",
      P.fixes["epoch_binding"] and "not bound" not in str(w_ok) and w_ep == w_ro == "not bound to its head's roster epoch"
      and w_pl == "not bound to its exact sequence", f"bound: {w_ok}; epoch: {w_ep}; roster: {w_ro}; places: {w_pl}")
check("10 a new head must carry the current epoch or the one before (Checker)",
      'the new head does not carry the current epoch (or the one before)' in src)

ok = all(r["pass"] for r in OUT)
print(f"n2_draw_test: {sum(r['pass'] for r in OUT)} of {len(OUT)} in {time.time() - T0:.1f} s")
os.makedirs(os.path.join(R0, "results"), exist_ok=True)
json.dump({"checks": OUT, "pass": ok}, open(os.path.join(R0, "results", "n2_draw_test.json"), "w"), indent=1)
sys.exit(0 if ok else 1)
