import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core, hidden, compact as cp, zk
from ecash2.core import Lab, Params, default_params

D = 1_000_000
RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "fc_bits_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def net(**kw):
    P = default_params(hidden_amounts=True, hidden_tiers=True, profile="tiers_2800", call_timeout=60.0,
                       **dict(dict(compact_proofs=True), **kw))
    L = Lab(P, seats=300, seed=31, stake=20_000 * D)
    return L, L.open_account("a", 100_000 * D, kind="coin"), L.open_account("b", 0, kind="coin")

def t_params():
    check("params.none_in_Params", Params().fc_bits is None)
    check("params.none_in_intro126", default_params().fc_bits is None and core.hidden_bits(default_params()) == 63)
    check("params.32_with_48", core.hidden_bits(Params(bal_bits=48, fc_bits=32)) == (48, 32))
    for bad in (dict(fc_bits=40), dict(bal_bits=48, fc_bits=63), dict(fc_bits="32")):
        try:
            Params(**bad)
            check(f"params.refused_{bad}", False, "accepted")
        except ValueError as e:
            check(f"params.refused_{bad}", True, e)
    check("params.same_width_is_none", core.hidden_bits(Params(fc_bits=63)) == 63)

def t_widths():
    prof = hidden.for_band(hidden.PROFILES["tiers_2800"], (1, 9_999_999)) if hasattr(hidden, "for_band") else \
        hidden.PROFILES["tiers_2800"]
    band = (1, 9_999_999)
    a = hidden._widths(hidden.with_bits(prof, 63), 1, band, False)
    b = hidden._widths(hidden.with_bits(prof, (48, 32)), 1, band, False)
    check("widths.as_built_512", sum(a) == 324 and cp._size(a) == 512, a)
    check("widths.48_32_256", sum(b) == 216 and cp._size(b) == 256, b)

def run_pays(L, a, b, tag):
    ok = True
    x = a.pay([{"payee": b.account, "amount": 5 * D}])
    y = b.pay([], [L.credit(x, 0)])
    z = a.pay([{"payee": b.account, "amount": 500 * D}])
    for c in (x, y, z):
        ok = ok and core.cert_valid(L.P, L.roster, c) is None
    return ok, x

def t_pay():
    L, a, b = net(bal_bits=48, fc_bits=32)
    ok, x = run_pays(L, a, b, "on")
    n = len(x.body["zk"]["rp"]) // 2
    check("pay.certified_48_32", ok)
    check("pay.proof_1120_bytes", n == 1120, n)
    L2, a2, b2 = net(bal_bits=48, fc_bits=32, compact_proofs=False)
    ok2, x2 = run_pays(L2, a2, b2, "sep")
    fc = len(x2.body["zk"]["fc"]) // 2
    check("separate.certified_48_32", ok2)
    check("separate.fc_proof_shorter", fc == zk.range_size(32), f"{fc} bytes, bal {len(x2.body['zk']['bal']) // 2}")
    return x, L

def t_other(x, L):

    P = L.P
    rate = core.body_rate(P, L.roster, x.body)
    P63 = default_params(hidden_amounts=True, hidden_tiers=True, compact_proofs=True, profile="tiers_2800")
    why = hidden.exact_why(x.body, x.body["zk"], rate, True, core.hidden_bits(P63), core.table_cap_units(P63, rate),
                           core.toll_rule(P63, rate))
    check("other.refused_at_63", why is not None, why)
    why2 = hidden.exact_why(x.body, x.body["zk"], rate, True, core.hidden_bits(P), core.table_cap_units(P, rate),
                            core.toll_rule(P, rate))
    check("other.held_at_48_32", why2 is None, why2)

def t_cap():
    try:
        cp.prove(b"cap", [24, 1 << 32], [zk.rand_scalar(), zk.rand_scalar()], [24, 32])
        check("cap.fee_credit_2_32_not_proven", False, "proved")
    except Exception as e:
        check("cap.fee_credit_2_32_not_proven", True, type(e).__name__)

def payer_part(L, a, b, amt, rounds):
    calls, acc = [], []
    s0, a0 = core.Checker.sign, core.Checker.accept

    def ts(self, *x, **k):
        t = time.perf_counter()
        try:
            return s0(self, *x, **k)
        finally:
            calls.append(time.perf_counter() - t)

    def ta(self, *x, **k):
        t = time.perf_counter()
        try:
            return a0(self, *x, **k)
        finally:
            acc.append(time.perf_counter() - t)
    core.Checker.sign, core.Checker.accept = ts, ta
    try:
        out = []
        for _ in range(rounds):
            calls.clear()
            acc.clear()
            t = time.perf_counter()
            a.pay([{"payee": b.account, "amount": amt}])
            w = time.perf_counter() - t
            out.append((w - sum(calls) - sum(acc), statistics.median(calls), statistics.median(acc) if acc else 0))
        return out
    finally:
        core.Checker.sign, core.Checker.accept = s0, a0

def t_latency(rounds):
    arms = {"as_built": net(), "48_32": net(bal_bits=48, fc_bits=32), "open": None}
    Lo = Lab(default_params(call_timeout=60.0), seats=300, seed=31, stake=20_000 * D)
    arms["open"] = (Lo, Lo.open_account("a", 100_000 * D), Lo.open_account("b", 0))
    for L, a, b in arms.values():
        L.P.fixes["parallel_calls"] = False
        a.pay([{"payee": b.account, "amount": 5 * D}])
    res = {k: {"5": [], "500": []} for k in arms}
    for r in range(rounds):
        for k in (list(arms) if r % 2 == 0 else list(arms)[::-1]):
            for amt, tag in ((5 * D, "5"), (500 * D, "500")):
                res[k][tag] += payer_part(*arms[k], amt, 1)
    med = {k: {t: {"payer_s": round(statistics.median(x[0] for x in v), 4),
                   "net_est_s": round(statistics.median(x[0] for x in v) + statistics.median(x[1] for x in v)
                                      + statistics.median(x[2] for x in v), 4)} for t, v in d.items()}
           for k, d in res.items()}
    for t in ("5", "500"):
        on, off, op = med["48_32"][t], med["as_built"][t], med["open"][t]
        check(f"latency.payer_{t}_faster", on["payer_s"] < off["payer_s"],
              f"payer {on['payer_s']} s against {off['payer_s']} s as built ({round(on['payer_s'] / off['payer_s'], 3)}); "
              f"network estimate {round(on['net_est_s'] / op['net_est_s'], 3)} of open against "
              f"{round(off['net_est_s'] / op['net_est_s'], 3)} (DERIVED)")
    return med

def main():
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    t_params()
    t_widths()
    x, L = t_pay()
    t_other(x, L)
    t_cap()
    med = t_latency(rounds) if rounds else "not run (rounds 0); see results/gapB/fc_bits_latency.json"
    n = sum(1 for r in RES if r["pass"])
    print(f"{n} of {len(RES)}", flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "gapB_fc_bits_test", "pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "blst": os.environ.get("ECASH2_BLST", ""), "rounds": rounds, "latency": med, "results": RES,
                   "basis": "MEASURED per call, 2-core cloud container, places one after another; network estimate "
                            "DERIVED"}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
