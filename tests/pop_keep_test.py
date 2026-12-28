import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import bls
from ecash2 import core
from ecash2.core import Lab, Params, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "pop_keep_test.json")
CALLS = [0]
_real = bls.pop_ok

def _counted(pk, pop):
    CALLS[0] += 1
    return _real(pk, pop)

bls.pop_ok = _counted

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    check("params.off_default", Params().pop_keep is False)
    ok = []
    for v in (1, "yes", None):
        try:
            Params(pop_keep=v)
            ok.append(False)
        except ValueError:
            ok.append(True)
    check("params.refused", all(ok) and Params(pop_keep=True).pop_keep is True, "1, 'yes', None refused; True taken")

def _epochs(on: bool, seats=120, n=3):
    lab = Lab(Params(**seed_preset("c32", pop_keep=on)), seats=seats, seed=3)
    calls = []
    for _ in range(n):
        CALLS[0] = 0
        lab.tick(1)
        calls.append(CALLS[0])
    return lab, calls

def t_off_and_kept():
    off, c_off = _epochs(False)
    on, c_on = _epochs(True)
    seats = len(off.checkers)
    check("off.checks_every_epoch", c_off == [seats] * 3, f"proof checks a change: {c_off} at {seats} seats")
    check("kept.none_after_first", c_on == [0, 0, 0], f"proof checks a change after the first epoch: {c_on}")
    same = all(sorted(a) == sorted(b) for a, b in zip(off.roster.bls, on.roster.bls)) and \
        len(off.roster.bls) == len(on.roster.bls) and all(len(r) == seats for r in on.roster.bls)
    check("kept.same_seats_admitted", same, f"{len(on.roster.bls)} epochs, {seats} keys each, both arms")
    return on

def t_new_and_bad(lab):
    c = lab.checkers[0]
    sk, pk, pop = bls.keygen()
    CALLS[0] = 0
    e = lab.rekey_bls(c.seat, pk, pop)
    check("new_key.checked_once", CALLS[0] == 1 and lab.roster.bls[e].get(c.seat) == pk.hex(),
          f"{CALLS[0]} proof check; admitted {lab.roster.bls[e].get(c.seat) == pk.hex()}")
    c.bsk, c.bpk, c.bpop = sk, pk, pop
    sk2, pk2, pop2 = bls.keygen()
    bad = bytearray(pop2)
    bad[-1] ^= 1
    d = lab.checkers[1]
    CALLS[0] = 0
    e = lab.rekey_bls(d.seat, pk2, bytes(bad))
    check("bad_pop.new_key_refused", CALLS[0] == 1 and d.seat not in lab.roster.bls[e],
          f"{CALLS[0]} proof check; seat admitted {d.seat in lab.roster.bls[e]}")
    _, _, other = bls.keygen()
    CALLS[0] = 0
    e = lab.rekey_bls(d.seat, d.bpk, other)
    check("bad_pop.kept_key_other_proof_refused", CALLS[0] == 1 and d.seat not in lab.roster.bls[e],
          f"{CALLS[0]} proof check; seat admitted {d.seat in lab.roster.bls[e]}")
    CALLS[0] = 0
    e = lab.rekey_bls(d.seat, d.bpk, other)
    check("bad_pop.refused_checked_again", CALLS[0] == 1 and d.seat not in lab.roster.bls[e], f"{CALLS[0]} proof check")
    CALLS[0] = 0
    e = lab.rekey_bls(d.seat, d.bpk, d.bpop)
    check("bad_pop.kept_pair_back", CALLS[0] == 0 and lab.roster.bls[e].get(d.seat) == d.bpk.hex(),
          f"{CALLS[0]} proof checks; admitted again with its kept pair")

def t_pays():
    P = Params(**seed_preset("c32", pop_keep=True))
    lab = Lab(P, seats=120, seed=5)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    lab.tick(3)
    lab.roster.slot_wait(a.head["round"] + 1)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    check("pays.after_epochs", len(c.sigs) >= P.n and getattr(a, "accept_error", None) is None, f"sigs {len(c.sigs)}")

def _time_change(on, seats, reps):
    lab = Lab(Params(**seed_preset("c32", pop_keep=on)), seats=seats, seed=3)
    lab.tick(1)
    ts = []
    for _ in range(reps):
        t = time.process_time()
        lab.tick(1)
        ts.append(time.process_time() - t)
    ts.sort()
    return ts[len(ts) // 2]

def t_cost():
    out = {}
    for seats, reps in ((120, 5), (1000, 3)):
        off, on = _time_change(False, seats, reps), _time_change(True, seats, reps)
        out[seats] = {"off_ms": round(off * 1000, 1), "on_ms": round(on * 1000, 1)}
        check(f"cost.epoch_change_{seats}", on < off, f"CPU an epoch change at {seats} seats, median of {reps}: off "
              f"{off * 1000:.1f} ms, on {on * 1000:.1f} ms (MEASURED, one process)")
    return out

def main():
    out = {}
    lab = None
    for t in (t_params, t_off_and_kept, t_new_and_bad, t_pays, t_cost):
        try:
            if t is t_new_and_bad:
                r = t(lab) if lab is not None else check("new_and_bad.skipped", False)
            else:
                r = t()
            if t is t_off_and_kept:
                lab = r
            if t is t_cost:
                out = r
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "cost": out, "results": RES}, f,
                  indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
