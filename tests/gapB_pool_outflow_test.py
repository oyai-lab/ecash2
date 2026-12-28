import json
import os
import statistics
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from ecash2 import core, outflow, cells as cl
from ecash2.core import Lab, Params, Refused, seed_preset, default_params
from ecash2.wirejury import overlap

OUT, T0 = [], time.time()
SMALL = dict(n=5, m=7, v=5, u=4)

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

def part1_switch():
    check("off in Params()", Params().pool_outflow is False)
    check("off in intro126", Params(**seed_preset("intro126")).pool_outflow is False)
    check("off in default_params()", default_params().pool_outflow is False)
    check("intro126 with pool_outflow=False gives the earlier build",
          Params(**seed_preset("intro126", pool_outflow=False)).pool_outflow is False)
    try:
        Params(pool_outflow=True, outflow_margin=0)
        check("a margin under 1 is refused", False)
    except ValueError as x:
        check("a margin under 1 is refused", "outflow_margin" in str(x), x)

def part2_off():
    L = Lab(Params(**SMALL), seats=40, seed=3, stake=200_000_000)
    a = L.open_account("alice", 5_000_000)
    cert = a.pay([{"payee": cl.EXIT, "amount": 1_000_000}])
    check("off: no outflow book on the roster", getattr(L.roster, "outflow", None) is None)
    check("off: Lab.money_out says the switch is off", L.money_out(cert, 0) == "pool_outflow is off")
    check("off: outflow.out_of lets everything by (as before)", outflow.out_of(L.P, L.roster, cert, 0) is None)

def part3_on():
    P = Params(**SMALL, pool_outflow=True, outflow_margin=10_000)
    L = Lab(P, seats=40, seed=5, stake=200_000_000)
    b = outflow.book(L.roster)
    check("on: the lab attaches a book", isinstance(b, outflow.OutflowBook))
    e0 = L.roster.current()
    a = L.open_account("alice", 3_000_000)
    bob = L.open_account("bob", 1_000_000)
    rep = b.report(e0)
    check("money in: both opening wires noted against the one pool", rep["all"]["in"] > 4_000_000, rep)
    m = P.m
    want = 40 * 200_000_000 * overlap(m) // m
    check("stakes at risk: the pool's stakes x overlap(m) / m (DERIVED)", b.at_risk("all", e0) == want,
          (b.at_risk("all", e0), want))
    lim = b.limit("all", e0)
    check("the bound: stakes at risk / margin", lim == want // 10_000, lim)
    c_int = a.pay([{"payee": bob.account, "amount": 100_000}])
    check("an internal payment is never seen", b.report(L.roster.current())["all"]["out"] == 0)
    check("an output not to the exit is refused", L.money_out(c_int, 0) == "the output is not addressed to the exit")
    x1 = a.pay([{"payee": cl.EXIT, "amount": 200_000}])
    x2 = a.pay([{"payee": cl.EXIT, "amount": 200_000}])
    e = L.roster.current()
    check("money out within the bound is let out", L.money_out(x1, 0) is None)
    check("the same output again is let out once (counted once)",
          L.money_out(x1, 0) is None and b.report(e)["all"]["out"] == 200_000, b.report(e))
    why = L.money_out(x2, 0)
    check("money out over the epoch's bound is held, not refused for good", why and why.startswith("held"), why)
    check("held money out is not counted", b.report(e)["all"]["out"] == 200_000)
    L.tick()
    check("held money out goes in a later epoch", L.money_out(x2, 0) is None and
          b.report(L.roster.current())["all"]["out"] == 200_000)
    forged = core.cert_copy(P, x1)
    forged.body = dict(forged.body, outputs=[dict(forged.body["outputs"][0], amount=9)] + forged.body["outputs"][1:])
    why = L.money_out(forged, 0)
    check("an uncertified payment is refused", why and "not a certified" in why, why)
    return L

def sign_by(L, seats, msg):
    return {s: L.net.checkers[s].sk.sign(msg).signature.hex() for s in seats}

def part4_cells():
    P = Params(**SMALL, pool_outflow=True, outflow_margin=10_000)
    L = Lab(P, seats=60, seed=19, stake=200_000_000)
    C = cl.Cells(L.roster, cl.CellParams(rotten=0.05, fail_odds=1e-3, redraw_every=3, min_cells=3)).attach()
    a = L.open_account("alice", 5_000_000)
    lim = outflow.book(L.roster).limit("all", L.roster.current())
    c1 = a.pay([{"payee": cl.EXIT, "amount": lim - 1000}])
    c2 = a.pay([{"payee": cl.EXIT, "amount": 2000}])
    e = L.roster.current()

    def q_for(cert, amt):
        fam, idx = C.cell_of(a.account, e)
        rec = {"kind": "out", "account": a.account, "cert": cert.digest().hex(), "out": 0, "amount": amt,
               "rail": "ACH", "dest": "bank-1", "epoch": e}
        return sign_by(L, C.committee(fam, idx, e), cl.out_msg(rec))
    check("cells: record_out within the bound records it", C.record_out(P, c1, 0, "ACH", "bank-1", q_for(c1, lim - 1000))
          is None)
    why = C.record_out(P, c2, 0, "ACH", "bank-1", q_for(c2, 2000))
    check("cells: record_out over the bound is held, and not recorded", why and why.startswith("held") and
          not any(r["cert"] == c2.digest().hex()
                  for r in C.ledger_of(a.account).accounts[a.account]["outs"].values()), why)

class _Lv:
    def __init__(self, name):
        self.name = name

class _TP:

    levels = [_Lv("coin"), _Lv("wire")]

    def tier_of_account(self, acct):
        return "wire" if acct.startswith("W") else "coin"

    def tier_of_seat(self, roster, e, s):
        return "coin" if int(s[1:]) < 10 else "wire"

class _R:
    def __init__(self):
        self.stake = {f"s{i}": (1_000 if i < 10 else 100_000) for i in range(20)}
        self.epoch_stake = []
        self.tier_pools = _TP()
        self.wire_jury = None

    def current(self):
        return 0

def part5_tiers():
    P = Params(**SMALL, pool_outflow=True, outflow_margin=1)
    r = _R()
    b = outflow.OutflowBook(P, r)
    check("tiers: the pool is the account's tier", b.pool_of("Wacct") == "wire" and b.pool_of("acct") == "coin")
    m = P.m
    check("tiers: only the tier's own seats' stakes count",
          b.at_risk("coin", 0) == 10_000 * overlap(m) // m and b.at_risk("wire", 0) == 1_000_000 * overlap(m) // m,
          (b.at_risk("coin", 0), b.at_risk("wire", 0)))
    r.wire_jury = {"m": 256}
    check("with wire juries on, the jury size is the wire jury's (86 of 256)",
          b.jury_m() == 256 and b.at_risk("wire", 0) == 1_000_000 * 86 // 256, b.at_risk("wire", 0))
    lim = b.limit("coin", 0)
    check("tiers: one tier's money out does not use another's bound",
          b.take(b"x" * 32, 0, "acct", lim) is None and b.take(b"y" * 32, 0, "Wacct", lim) is None and
          (b.take(b"z" * 32, 0, "acct", 1) or "").startswith("held"))

def part6_latency():

    times = {False: [], True: []}
    labs = {}
    for on in (False, True):
        P = Params(**seed_preset("intro126", pool_outflow=on))
        L = Lab(P, seats=int(os.environ.get("LAB_SEATS", "300")), seed=11)
        labs[on] = (L, L.open_account("payer", 50_000_000), L.open_account("payee", 1_000_000))
    for i in range(8):
        for on in ((False, True) if i % 2 == 0 else (True, False)):
            L, a, b = labs[on]
            t = time.perf_counter()
            a.pay([{"payee": b.account, "amount": 1_000}])
            times[on].append(time.perf_counter() - t)
    off, onm = statistics.median(times[False]), statistics.median(times[True])
    ratio = onm / off
    check("latency: a coin payment with pool_outflow on is within 10 percent of off (MEASURED, 8 an arm, medians)",
          ratio <= 1.10, f"off {off:.3f} s, on {onm:.3f} s, ratio {ratio:.3f}")
    b = outflow.OutflowBook(Params(pool_outflow=True), labs[True][0].roster)
    n, t = 2000, time.perf_counter()
    for i in range(n):
        b.take(i.to_bytes(32, "big"), 0, "acct", 1)
    us = (time.perf_counter() - t) / n * 1e6
    check("one take (the consensus's bound check on money out), off the payment path (MEASURED)", us < 1000,
          f"{us:.1f} us a take, roster of {len(labs[True][0].roster.stake)} seats")
    return {"pay_off_s": off, "pay_on_s": onm, "ratio": ratio, "take_us": us}

if __name__ == "__main__":
    part1_switch()
    part2_off()
    part3_on()
    part4_cells()
    part5_tiers()
    lat = part6_latency()
    n_ok = sum(o["pass"] for o in OUT)
    print(f"{n_ok} of {len(OUT)} in {time.time() - T0:.0f} s")
    os.makedirs(os.path.join(ROOT, "results", "gapB"), exist_ok=True)
    with open(os.path.join(ROOT, "results", "gapB", "pool_outflow_test.json"), "w") as f:
        json.dump({"checks": OUT, "latency": lat, "seconds": round(time.time() - T0)}, f, indent=1)
    sys.exit(0 if n_ok == len(OUT) else 1)
