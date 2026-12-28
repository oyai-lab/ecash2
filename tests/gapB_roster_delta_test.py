import json
import os
import random
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from ecash2 import bls
from ecash2.core import Roster

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def bls_pairs(n):
    out = []
    for i in range(n):
        sk, pk = bls.keygen(os.urandom(32)) if hasattr(bls, "keygen") else (None, None)
        out.append((sk, pk))
    return out

def make_keys(n):

    from ecash2.core import Checker, Net, Params
    P, r, net = Params(), Roster(), Net()
    pairs = []
    for i in range(n):
        c = Checker(f"k{i}", P, r, net, None)
        pairs.append((c.bpk, c.bpop))
    return pairs

def snapshot(r: Roster, e: int):
    return {"seats": dict(r.epochs[e]), "bls": dict(r.bls[e]), "stake": dict(r.epoch_stake[e]),
            "lots": sorted((s, r.lot_epoch[s]) for s in r.epochs[e]),
            "refused": sorted({(x[1], x[2]) for x in r.refused_keys if x[0] <= e})}

def run_equivalence(seed, epochs=25, n0=40):
    rnd = random.Random(seed)
    keys = make_keys(n0 + 30)
    A, B = Roster(), Roster()
    for R in (A, B):
        R.pop_keep = True
    B.roster_delta = True
    sign = {f"s{i:03d}": os.urandom(32).hex() for i in range(n0)}
    blsk = {s: keys[i] for i, s in enumerate(sign)}
    nxt = n0
    stake = {s: 1_000_000 for s in sign}
    ok = True
    for ep in range(epochs):
        if ep:
            for _ in range(rnd.randint(0, 4)):
                op = rnd.choice(["join", "leave", "rekey", "steal", "twin", "blsswap", "blscopy", "blsbad", "tomb",
                                 "stake", "stake", "stakedel", "stakewhole", "none"])
                names = sorted(sign)
                if op == "join" and nxt < len(keys):
                    s = f"s{nxt:03d}"
                    sign[s], blsk[s], stake[s] = os.urandom(32).hex(), keys[nxt], 1_000_000
                    for R in (A, B):
                        R.stake[s] = 1_000_000
                    nxt += 1
                elif op == "leave" and names:
                    s = rnd.choice(names)
                    sign.pop(s), blsk.pop(s, None)
                elif op == "rekey" and names:
                    sign[rnd.choice(names)] = os.urandom(32).hex()
                elif op == "steal" and len(names) > 1:
                    a, b = rnd.sample(names, 2)
                    sign[a] = sign[b]
                elif op == "twin" and len(names) > 1:
                    a, b = rnd.sample(names, 2)
                    k = os.urandom(32).hex()
                    sign[a] = sign[b] = k
                elif op == "blsswap" and len(names) > 1:
                    a, b = rnd.sample(names, 2)
                    if a in blsk and b in blsk:
                        blsk[a], blsk[b] = blsk[b], blsk[a]
                elif op == "blscopy" and len(names) > 1:
                    a, b = rnd.sample(names, 2)
                    if b in blsk:
                        blsk[a] = blsk[b]
                elif op == "blsbad" and len(names) > 1:
                    a, b = rnd.sample(names, 2)
                    if a in blsk and b in blsk:
                        blsk[a] = (blsk[a][0], blsk[b][1])
                elif op == "tomb" and names:
                    s = rnd.choice(names)
                    A.tombstoned.add(s), B.tombstoned.add(s)
                elif op == "stake" and names:
                    s, v = rnd.choice(names), rnd.randint(1, 5_000_000)
                    stake[s] = v
                    how = rnd.choice(["set", "add", "update", "ior", "setdefault"])
                    if how == "add" and s not in A.stake:
                        how = "set"
                    for R in (A, B):
                        if how == "set":
                            R.stake[s] = v
                        elif how == "add" and s in R.stake:
                            R.stake[s] += v - R.stake[s]
                        elif how == "update":
                            R.stake.update({s: v})
                        elif how == "ior":
                            R.stake |= {s: v}
                        else:
                            R.stake.pop(s, None)
                            R.stake.setdefault(s, v)
                elif op == "stakedel" and names:
                    s = rnd.choice(names)
                    stake.pop(s, None)
                    for R in (A, B):
                        if rnd.random() < 0.5:
                            R.stake.pop(s, None)
                        elif s in R.stake:
                            del R.stake[s]
                elif op == "stakewhole":
                    for R in (A, B):
                        R.stake = dict(stake)
        for R in (A, B):
            if ep == 0:
                R.stake.update(stake)
            R.new_epoch(dict(sign), dict(blsk), True, True, True, True)
        sa, sb = snapshot(A, ep), snapshot(B, ep)
        if sa != sb:
            diff = {k: (sa[k], sb[k]) for k in sa if sa[k] != sb[k]}
            check(f"seed {seed} epoch {ep}: delta equals full", False, str(diff)[:400])
            return False
    same = (A.sign_key_holder == B.sign_key_holder and A.bond_key == B.bond_key and A.past_bonds == B.past_bonds)
    check(f"seed {seed}: {epochs} epochs, every epoch's seats, BLS keys, stakes, lots and refusals the same (each refusal once: the delta path logs a refusal when the seat's input changes, the full path every epoch it stays); key "
          f"holders and bonds the same", ok and same)
    return ok and same

def timing(n=200_000, frac=0.01):
    res = {}
    for delta in (False, True):
        R = Roster()
        R.roster_delta = delta
        seats = {f"s{i:08d}": os.urandom(32).hex() for i in range(n)}
        for s in seats:
            R.stake[s] = 22_000_000
        R.new_epoch(seats, None, False, True, True, True)
        t = time.perf_counter(); R.new_epoch(dict(seats), None, False, True, True, True); same = time.perf_counter() - t
        for s in list(seats)[: int(n * frac)]:
            seats[s] = os.urandom(32).hex()
        t = time.perf_counter(); R.new_epoch(dict(seats), None, False, True, True, True); ch = time.perf_counter() - t
        res["delta" if delta else "full"] = {"no_change_s": round(same, 4), "one_percent_s": round(ch, 4)}
    f, d = res["full"], res["delta"]
    check(f"timing at {n} seats (MEASURED): an epoch change with no seat changed, full {f['no_change_s']} s, delta "
          f"{d['no_change_s']} s; with 1 percent changed, full {f['one_percent_s']} s, delta {d['one_percent_s']} s",
          d["no_change_s"] < f["no_change_s"] and d["one_percent_s"] < f["one_percent_s"])
    return res

if __name__ == "__main__":
    for sd in range(int(os.environ.get("SEEDS", "6"))):
        run_equivalence(sd)
    t = timing()
    n_ok = sum(o["pass"] for o in OUT)
    print(f"{n_ok} of {len(OUT)} in {time.time() - T0:.0f} s")
    with open(os.path.join(ROOT, "results", "gapB", "roster_delta_test.json"), "w") as f:
        json.dump({"checks": OUT, "timing": t, "seconds": round(time.time() - T0)}, f, indent=1)
    sys.exit(0 if n_ok == len(OUT) else 1)
