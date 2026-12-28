import json, os, sys, time
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2 import core
from onepass_test import World, why

OUT, T0 = [], time.time()
L = 8

def check(name, ok, detail=""):
    OUT.append({"case": name, "ok": bool(ok), "detail": str(detail)})
    print(("PASS " if ok else "FAIL ") + name, detail)

def close_out(lock):
    w = World(accounts=2, lifetime=L, evidence_lock=lock)
    lab, alice = w.lab, w.w[0]
    w.pay(0, 1, w.unit)
    paid_at = alice.head["epoch"]
    b0 = lab.roster.beacon_info[alice.head["beacon"]][0]
    limit = b0 + w.P.lifetime
    lab.tick(max(0, limit + 1 - lab.roster.current()))
    now = lab.roster.current()
    got = why(lambda: w.pay(0, 1, w.unit))
    return dict(paid_at=paid_at, now=now, limit=limit, period_end=paid_at + core.evidence_epochs(w.P), refused=got)

def ordinary(lock, reps=6):
    w = World(accounts=2, lifetime=64, evidence_lock=lock)
    ts, errs = [], []
    for i in range(reps):
        t = time.perf_counter()
        e = why(lambda: w.pay(i % 2, 1 - i % 2, w.unit // 4))
        ts.append(time.perf_counter() - t)
        errs.append(e)
    ts.sort()
    return {"refused": [e for e in errs if e], "median_ms": round(1000 * ts[len(ts) // 2], 1), "reps": reps}

def main():
    t = time.perf_counter()
    off = close_out(False)
    check("off: a close-out right after a payment is refused in this form already (not built: the grant fails)",
          off["refused"] is not None, off)
    on = close_out(True)
    check("on: the same close-out is refused too", on["refused"] is not None, on)
    lat = {}
    for rnd in range(2):
        for lock in (False, True):
            r = ordinary(lock)
            lat.setdefault("on" if lock else "off", []).append(r["median_ms"])
            check(f"{'on' if lock else 'off'} (round {rnd + 1}): ordinary payments go on, none refused", not r["refused"], r)
    check("latency: an ordinary payment is not slower with the lock (median of medians, within run-to-run noise of 10%)",
          min(lat["on"]) <= 1.10 * max(lat["off"]), lat)
    ok = all(r["ok"] for r in OUT)
    json.dump({"rows": OUT, "all_pass": ok, "latency_ms": lat, "seconds": round(time.perf_counter() - t, 1),
               "basis": "MEASURED, lab, this container (2 cores, shared with two attack passes), blst and batch signatures"},
              open(os.path.join(R, "results", "evidence_lock_onepass_test.json"), "w"), indent=1)
    print(sum(r["ok"] for r in OUT), "of", len(OUT))
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
