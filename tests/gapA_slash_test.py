import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import slash
from ecash2.core import Lab, Params, Refused, burn, default_params, acceptance_ok
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_slash_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(f):
    try:
        f()
    except Refused as e:
        return True, e.why
    return False, "no refusal"

def t_params():
    D, P0, E = default_params(), Params(), default_params(slash_hold=False)
    check("params.intro126_slash_hold_beside_evidence_lock", D.slash_hold and D.evidence_lock,
          (D.slash_hold, D.evidence_lock, D.unbond_epochs, D.refund_delay))
    check("params.off_in_Params_and_by_override", not P0.slash_hold and not E.slash_hold)

def t_sync_same():

    orig = slash.Hold.sync

    def both(self, e):
        orig(self, e)
        sh = self.__dict__.setdefault("_shadow", slash.Hold(self.P, self.roster))
        sh._sync_quadratic(e)

    orig_burn = slash.Hold.burn

    def burn_both(self, holders):
        if "_shadow" in self.__dict__:
            orig_burn(self._shadow, holders)
        return orig_burn(self, holders)

    slash.Hold.sync, slash.Hold.burn = both, burn_both
    try:
        cases = []
        for kw, seats in ((dict(), 30), (dict(key_rotation=True), 24)):
            lab = Lab(Params(n=10, m=12, v=6, u=5, slash_hold=True, **kw), seats=seats, seed=9, stake=200_000_000)
            lab.tick()
            lab.eject(["s00003", "s00007"])
            lab.tick(2)
            lab.eject(["s00003"])
            burn(lab.roster, ["s00011"], epoch=lab.roster.current())
            lab.tick(3)
            h = lab.roster.hold
            cases.append((h.deposits == h._shadow.deposits and h.by_key == h._shadow.by_key, len(h.deposits),
                          sum(d["closed"] is not None for d in h.deposits.values())))
        P0e = default_params().epoch_seconds
        lab = Lab(default_params(), seats=400, seed=4)
        lab.clock_tick(1000.0)
        lab.clock_tick(1000.0 + 3 * P0e)
        lab.eject(["s00010"])
        h = lab.roster.hold
        cases.append((h.deposits == h._shadow.deposits and h.by_key == h._shadow.by_key, len(h.deposits),
                      sum(d["closed"] is not None for d in h.deposits.values())))
    finally:
        slash.Hold.sync, slash.Hold.burn = orig, orig_burn
    check("sync.linear_equals_quadratic", all(c[0] for c in cases),
          "; ".join(f"{n} deposits, {c} closed" for _, n, c in cases))

def t_intro126():
    P = default_params()
    lab = Lab(P, seats=400, seed=3)
    R, h = lab.roster, lab.roster.hold
    check("intro126.every_seat_a_held_deposit", h is not None and len(h.deposits) == 400 and
          all(d["state"] == "held" and d["closed"] is None for d in h.deposits.values()), len(h.deposits) if h else None)
    a, b = lab.open_account("a", 90_000_000), lab.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000}])
    c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
    check("intro126.pays_and_folds", acceptance_ok(P, R, c2) is None and h.pool == 0, f"sigs {len(c.sigs)}")
    e0 = len(R.epochs)
    lab.clock_tick(5000.0)
    k = lab.clock_tick(5000.0 + 3 * P.epoch_seconds)
    check("intro126.timed_epochs_keep_deposits", k == 3 and len(R.epochs) == e0 + 3 and len(h.deposits) == 400 and
          all(d["closed"] is None for d in h.deposits.values()), f"{k} epochs")
    s = "s00004"
    r = burn(R, [s], epoch=R.current())
    d = h.deposit_of(s, R.bond_key[s])
    check("intro126.burn_on_proof_no_vote", d["state"] == "burned" and h.pool == d["amount"] == r["burned"] > 0,
          f"{h.pool} burned")
    ok, why = refuses(lambda: h.refund(d["id"], s, {}))
    check("intro126.burned_never_refunded", ok, why)
    s2 = "s00009"
    k2 = R.bond_key[s2]
    lab.eject([s2])
    d2 = h.deposit_of(s2, k2)
    every = [x.seat for x in lab.checkers if x.seat not in R.tombstoned]

    def sigs(seats):
        out = {}
        for x in seats:
            try:
                out[x] = slash.sign_refund(lab.net.checkers[x], h, d2["id"])
            except Refused:
                pass
        return out

    ok, why = refuses(lambda: h.refund(d2["id"], s2, sigs(every)))
    check("intro126.no_refund_before_evidence_time", ok and d2["closed"] is not None, why)
    lab.tick(P.unbond_epochs + P.refund_delay)
    every = [x.seat for x in lab.checkers if x.seat not in R.tombstoned]
    es = R.epoch_stake[R.current()]
    total = sum(es.values())
    two3 = []
    for x in sorted(every):
        if 3 * (sum(es[y] for y in two3) + es[x]) > 2 * total:
            break
        two3.append(x)
    ok, why = refuses(lambda: h.refund(d2["id"], s2, sigs(two3)))
    check("intro126.two_thirds_not_more_cannot_refund", ok, why)
    allsig = sigs(every)
    ok, why = refuses(lambda: h.refund(d2["id"], "s00001", allsig))
    check("intro126.refund_only_to_who_paid_in", ok, why)
    paid = h.refund(d2["id"], s2, allsig)
    check("intro126.honest_leaver_refunded", paid == d2["amount"] > 0 and d2["state"] == "refunded", paid)

def t_cost():
    class FakeRoster:
        def __init__(self, n):
            self.epochs = [{f"s{i:06d}": f"k{i}" for i in range(n)}]
            self.rotated, self.stake = {}, {f"s{i:06d}": 1 for i in range(n)}
            self.bond_key = dict(self.epochs[0])

    def later(n, arm, reps=3):

        R = FakeRoster(n)
        h = slash.Hold(Params(), R)
        f = h.sync if arm == "linear" else h._sync_quadratic
        f(0)
        R.epochs.append(dict(R.epochs[0]))
        best = None
        for _ in range(reps):
            t = time.perf_counter()
            f(1)
            d = time.perf_counter() - t
            best = d if best is None else min(best, d)
        return best
    def bare(n, reps=3):

        by = {(f"s{i:06d}", f"k{i}"): i for i in range(n)}
        dep = {i: {"closed": None} for i in range(n)}
        seats = {f"s{i:06d}": f"k{i}" for i in range(n)}
        best = None
        for _ in range(reps):
            t = time.perf_counter()
            ko, oo = {}, {}
            for (ps, pk), m in by.items():
                ko.setdefault(m, []).append(pk)
                if dep[m]["closed"] is None:
                    oo.setdefault(ps, []).append((ps, pk))
            for s, k in seats.items():
                if (s, k) in by:
                    continue
            d = time.perf_counter() - t
            best = d if best is None else min(best, d)
        return best
    out = {"400": {"linear": later(400, "linear"), "quadratic": later(400, "quadratic")},
           "2000": {"linear": later(2_000, "linear"), "quadratic": later(2_000, "quadratic", 1)},
           "10000": {"linear": later(10_000, "linear"), "bare": bare(10_000)},
           "20000": {"linear": later(20_000, "linear")},
           "40000": {"linear": later(40_000, "linear"), "bare": bare(40_000)}}
    TIMES["sync_later_epoch_s"] = out

    grow = out["40000"]["linear"] / out["10000"]["linear"]
    grow_bare = out["40000"]["bare"] / out["10000"]["bare"]
    ok = out["2000"]["linear"] < out["2000"]["quadratic"] and grow < 2 * grow_bare
    check("cost.sync_linear", ok, "; ".join(
        f"{n} seats: later epoch {r['linear'] * 1e3:.1f} ms" +
        (f" (quadratic {r['quadratic'] * 1e3:.0f} ms)" if "quadratic" in r else "")
        for n, r in out.items()) + f"; 10,000 to 40,000: sync x{grow:.2f}, bare dict work x{grow_bare:.2f}"
        " (MEASURED, best of 3)")

def t_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(slash_hold=False)), ("on", {})):
        P = default_params(**kw)
        lab = Lab(P, seats=400, seed=51)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = {"off": [], "on": []}, {"off": [], "on": []}
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if i >= 1:
                tp[arm].append(d1)
                tf[arm].append(d2)
    o = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])} for arm in tp}
    rp = o["on"]["pay_median_s"] / o["off"]["pay_median_s"]
    rf = o["on"]["fold_median_s"] / o["off"]["fold_median_s"]
    o.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = o
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_sync_same, t_intro126, t_cost, t_latency):
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".ran", False, repr(e))
n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as fh:
    json.dump({"test": "gapA_slash_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
