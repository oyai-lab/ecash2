import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from ecash2.core import H, Params, Roster, Refused, head_seed, signer_places, verifier_places, wire_verifier_places

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def keys(prefix, n):
    return {f"{prefix}{i:04d}": os.urandom(32).hex() for i in range(n)}

def refuses(f):
    try:
        f()
    except Refused as x:
        return True, x.why
    return False, "no refusal"

OFF = Params(n=31, m=35, v=20, u=16)
ON = Params(n=31, m=35, v=20, u=16, epoch_rand=True)
R = Roster()
R.epoch_rand_on = True
pool = keys("a", 120)
R.new_epoch(pool, require_pop=False)
beacon = os.urandom(32).hex()
R.beacons[beacon] = "acct-A"
R.beacon_info[beacon] = (0, "00")
h0 = {"account": "acct-A", "index": 7, "balance": 500, "fee_credit": 3, "epoch": 0, "beacon": beacon}

check("1 off: the seed is account, index and beacon only, as before",
      head_seed(OFF, h0) == H("seed", "acct-A", 7, beacon))
check("2 on: the seed also takes R_0", head_seed(ON, h0, R) == H("seed", "acct-A", 7, beacon, R.epoch_rand[0]))
s_on, v_on = signer_places(ON, R, h0), verifier_places(ON, R, h0)
check("3 on: 35 signer and 20 checker places, disjoint, one ranking",
      len(s_on) == 35 and len(v_on) == 20 and not set(s_on) & set(v_on))
check("4 on: the draw differs from the plain one", s_on != signer_places(OFF, R, h0), "rendezvous over a new seed")
check("5 on: contents do not move the draw", signer_places(ON, R, dict(h0, balance=1, fee_credit=0)) == s_on)

h1 = dict(h0, epoch=1)
ok, why = refuses(lambda: head_seed(ON, h1, R))
check("6 on: no seed, so no place, for an epoch that does not exist yet", ok, why)
ok, why = refuses(lambda: head_seed(ON, h0))
check("7 on: a draw without the roster is refused, never silently plain", ok, why)

d0 = R.digest(0)
R.new_epoch(pool, require_pop=False)
check("8 the same seats in a new epoch get a fresh R", R.epoch_rand[1] != R.epoch_rand[0])
s1 = signer_places(ON, R, h1)
check("9 on: the same slot dated in epoch 1 draws anew from the same seats", s1 != s_on and set(s1) <= set(pool))
check("10 on: a head's places do not change once its epoch exists", signer_places(ON, R, h0) == s_on and R.digest(0) == d0)

R2 = Roster()
R2.new_epoch(pool, require_pop=False)
check("11 off: the roster digest is as before (R_e not bound)",
      R2.digest(0) == H("roster", 0, __import__("ecash2.core", fromlist=["canon"]).canon(R2.epochs[0]),
                        __import__("ecash2.core", fromlist=["canon"]).canon({})).hex())
R2.epoch_rand_on = True
check("12 on: the roster digest binds R_e", R2.digest(0) != H("roster", 0, __import__("ecash2.core", fromlist=["canon"]).canon(R2.epochs[0]),
                                                              __import__("ecash2.core", fromlist=["canon"]).canon({})).hex())

w = {"rail": "ACH", "ext_id": "w-1", "epoch": 0}
check("13 on: wire checkers take R_e too", wire_verifier_places(ON, R, w) != wire_verifier_places(OFF, R, w))

firsts = set()
for e in range(2, 40):
    R.new_epoch(pool, require_pop=False)
    firsts.add(signer_places(ON, R, dict(h0, epoch=e))[0])
check("14 on: the first place of one slot over 38 epochs spreads over the pool", len(firsts) >= 25, f"{len(firsts)} distinct")

if "pay" in sys.argv[1:]:
    from ecash2.core import Lab
    P = Params(n=31, m=35, v=20, u=16, epoch_rand=True)
    lab = Lab(P, seats=120, seed=11)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    check("15 on: a payment certifies and is accepted in a Lab", c.accept is not None and len(c.accept) >= P.u,
          f"{len(c.accept or {})} acceptances")
    c2 = b.pay([{"payee": a.account, "amount": 400_000}], [lab.credit(c, 0)])
    check("16 on: the payee folds the credit and pays on", c2 is not None and len(c2.accept or {}) >= P.u)
    lab.tick()
    c3 = a.pay([{"payee": b.account, "amount": 100_000}])
    check("17 on: a payment after a new epoch (fresh R_e) goes through", c3 is not None)

fails = [o for o in OUT if not o["pass"]]
print(f"{len(OUT) - len(fails)} of {len(OUT)} pass, {time.time() - T0:.1f} s")
os.makedirs(os.path.join(R0, "results"), exist_ok=True)
json.dump({"checks": OUT, "seconds": round(time.time() - T0, 1)},
          open(os.path.join(R0, "results", "epoch_rand_test.json"), "w"), indent=1)
sys.exit(1 if fails else 0)
