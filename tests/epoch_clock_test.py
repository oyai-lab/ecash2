import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, seed_preset, signer_places, verifier_places

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "epoch_clock_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    check("params.off_default", Params().epoch_seconds == 0)
    ok = []
    for v in (5, 9.5, -1, True, "120"):
        try:
            Params(epoch_seconds=v)
            ok.append(False)
        except ValueError:
            ok.append(True)
    check("params.refused", all(ok) and Params(epoch_seconds=120).epoch_seconds == 120 and
          Params(epoch_seconds=10).epoch_seconds == 10,
          "5, 9.5 (below call_timeout 10), -1, True, '120' refused; 120 and 10 taken")

def t_off():
    lab = Lab(Params(**seed_preset("c32")), seats=120, seed=3)
    e0 = len(lab.roster.epochs)
    n = sum(lab.clock_tick(t) for t in (0.0, 500.0, 10_000.0))
    check("off.no_epochs", n == 0 and len(lab.roster.epochs) == e0, f"epochs {e0} -> {len(lab.roster.epochs)}")

def t_clock_and_pinned():
    P = Params(**seed_preset("c32", epoch_seconds=120.0))
    lab = Lab(P, seats=120, seed=3)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    e0 = len(lab.roster.epochs)
    steps = [lab.clock_tick(1000.0), lab.clock_tick(1119.0), lab.clock_tick(1120.0)]
    check("clock.one_epoch_at_120", steps == [0, 0, 1] and len(lab.roster.epochs) == e0 + 1, f"{steps}")
    lab.roster.slot_wait(a.head["round"] + 1)
    sp0, vp0 = signer_places(P, lab.roster, a.head), verifier_places(P, lab.roster, a.head)
    t = time.time()
    k = lab.clock_tick(1720.0)
    dt = (time.time() - t) / max(k, 1)
    sp1, vp1 = signer_places(P, lab.roster, a.head), verifier_places(P, lab.roster, a.head)
    check("clock.five_epochs", k == 5 and len(lab.roster.epochs) == e0 + 6, f"{k} epochs")
    check("pinned.same_places", sp0 == sp1 and vp0 == vp1, f"signers {len(sp1)}, checkers {len(vp1)}")
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    check("pinned.pays_after_epochs", len(c.sigs) >= P.n and getattr(a, "accept_error", None) is None,
          f"sigs {len(c.sigs)}")
    r = lab.roster
    one = {"seats": r.epochs[-1], "bls": r.bls[-1], "stake": r.epoch_stake[-1]}
    nbytes = len(json.dumps(one, sort_keys=True, separators=(",", ":")).encode())
    check("cost.epoch_change", True, f"{dt * 1000:.1f} ms an epoch change at {len(lab.checkers)} seats (MEASURED, one "
          f"process); {nbytes:,} bytes of roster records an epoch (MEASURED, canonical JSON); 720 epochs a day at 120 s "
          f"(DERIVED)")
    return dt, nbytes

def main():
    out = {}
    for t in (t_params, t_off, t_clock_and_pinned):
        try:
            r = t()
            if r:
                out["epoch_change_s"], out["epoch_bytes"] = round(r[0], 4), r[1]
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
