import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally
from ecash2.core import Lab, Params, seed_preset, default_params, acceptance_ok, valid_approvers
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_tally_strike_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
OFF = dict(tally_strike=False, tally_checker_refute=False)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0, E = default_params(), Params(), default_params(**OFF)
    check("params.default_on", D.tally_strike is True and D.tally_checker_refute is True and D.miss_tally)
    check("params.off_unchanged", P0.tally_strike is False and P0.tally_checker_refute is False)
    check("params.earlier_intro126_by_override", not E.tally_strike and not E.tally_checker_refute)
    for bad in (dict(tally_strike=1), dict(tally_checker_refute="yes")):
        try:
            Params(**seed_preset("c32", miss_tally=True, **bad))
            check(f"params.{list(bad)[0]}_must_be_bool", False)
        except ValueError:
            check(f"params.{list(bad)[0]}_must_be_bool", True)

def run(kind, strike, cref, close_first=True, seed=71):

    P = Params(**seed_preset("c32", miss_tally=True, tally_false_penalty=False, tally_strike=strike,
                             tally_checker_refute=cref))
    lab = Lab(P, seats=160, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    lab.roster.slot_wait(a.head["round"] + 1)
    h = a.head
    sig_places, chk_places = [j[0] for j in misstally.juries(P, lab.roster, h)]
    if kind == "silent":
        x = sig_places[-1]
        lab.set_behavior([x], "silent")
        c = a.pay([{"payee": b.account, "amount": 1_000}])
    else:
        c = a.pay([{"payee": b.account, "amount": 1_000}])
        on = sorted(c.sigs or {}) if kind == "signer" else valid_approvers(P, lab.roster, c)
        x = next(s for s in (sig_places if kind == "signer" else chk_places) if s in on)
        lab.set_behavior([x], "silent")
    on_cert = x in (c.sigs or {}) or x in valid_approvers(P, lab.roster, c)
    lab.tally_send(h, misstally.statements(lab, h, accused=[x]))
    e = lab.roster.current()
    book = lab.roster.tally_book
    if close_first:
        lab.tally_close(e)
    before = len(book.proven(e).get(x, []))
    named = book.refute(P, lab.roster, c)
    if not close_first:
        lab.tally_close(e)
    after = len(book.proven(e).get(x, []))
    return on_cert, before, after, named, sum(len(t.pending) for t in book.tallies)

def t_strike():
    on_cert, before, after, named, _ = run("signer", True, False)
    check("strike.signer_proof_struck_with_switch_on", on_cert and before == 1 and after == 0 and len(named) >= 31,
          f"on cert {on_cert}; proven {before} then {after}; statements named {len(named)}")
    on_cert, before, after, named, _ = run("signer", False, False)
    check("strike.signer_proof_stands_with_switch_off", on_cert and before == 1 and after == 1,
          f"proven {before} then {after}")
    on_cert, before, after, named, left = run("signer", True, False, close_first=False)
    check("strike.signer_pending_dropped_before_close", on_cert and before == 0 and after == 0 and len(named) >= 31
          and left == 0, f"{len(named)} statements dropped, pending left {left}")

def t_checker():
    on_cert, before, after, named, _ = run("checker", True, True)
    check("checker.approval_strikes_proof", on_cert and before == 1 and after == 0,
          f"on cert {on_cert}; proven {before} then {after}")
    on_cert, before, after, named, left = run("checker", True, True, close_first=False)
    check("checker.approval_refutes_pending_statements", on_cert and len(named) >= 26 and after == 0 and left == 0,
          f"{len(named)} statements dropped, proven after close {after}")
    on_cert, before, after, named, _ = run("checker", True, False)
    check("checker.no_refute_with_switch_off_as_built", on_cert and before == 1 and after == 1 and named == [],
          f"proven {before} then {after}")

def t_true():
    on_cert, before, after, named, _ = run("silent", True, True)
    check("true.silent_on_payment_stays_proven", not on_cert and before == 1 and after == 1 and named == [],
          f"on cert {on_cert}; proven {before} then {after}")

def t_intro126_latency(n=N):
    arms = {}
    for arm, kw in (("off", OFF), ("on", {})):
        P = default_params(**kw)
        lab = Lab(P, seats=400, seed=51)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = {"off": [], "on": []}, {"off": [], "on": []}
    certs = []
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
            if arm == "on":
                certs.append(c)
            if i >= 1:
                tp[arm].append(d1)
                tf[arm].append(d2)
    P, lab = arms["on"][0], arms["on"][1]
    for c in certs:
        lab.tally_send(c.body["old_head"])
    named = [p for c in certs for p in lab.roster.tally_book.refute(P, lab.roster, c)]
    proven = lab.tally_close(lab.roster.current())
    check("intro126.honest_path_nothing_proven_nothing_refuted", P.tally_strike and P.tally_checker_refute and
          not proven and not named, f"{len(certs)} payments tallied and refuted: proven {len(proven)}, named {len(named)}")
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_strike, t_checker, t_true, t_intro126_latency):
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as z:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".ran", False, repr(z))
n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as fh:
    json.dump({"test": "gapA_tally_strike_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
