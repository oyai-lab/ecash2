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
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_tally_answer_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0, E = default_params(), Params(), default_params(tally_answer=False)
    check("params.default_on", D.tally_answer is True and D.miss_tally and D.tally_strike and D.tally_checker_refute)
    check("params.off_unchanged", P0.tally_answer is False)
    check("params.earlier_intro126_by_override", E.tally_answer is False)
    try:
        Params(**seed_preset("c32", miss_tally=True, tally_answer=1))
        check("params.must_be_bool", False)
    except ValueError:
        check("params.must_be_bool", True)
    Q = default_params(miss_tally=False)
    check("params.acts_only_with_miss_tally", Q.tally_answer and not Q.miss_tally)

def run(kind, answer_on, early=False, seed=71, pays=1):

    P = Params(**seed_preset("c32", miss_tally=True, tally_false_penalty=False, tally_strike=True,
                             tally_checker_refute=True, tally_answer=answer_on,
                             tally_min=1))
    lab = Lab(P, seats=160, seed=seed)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    x, heads = None, []
    for i in range(pays):
        lab.roster.slot_wait(a.head["round"] + 1)
        h = a.head
        sig_places, chk_places = [j[0] for j in misstally.juries(P, lab.roster, h)]
        if kind in ("silent", "late"):
            x = x if x in sig_places else next(s for s in reversed(sig_places) if s not in chk_places)
            lab.set_behavior([x], "silent")
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            st = misstally.statements(lab, h, accused=[x])
            if kind == "late":
                lab.set_behavior([x], "honest")
        else:
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            on = sorted(c.sigs or {}) if kind == "signer" else valid_approvers(P, lab.roster, c)
            pool = sig_places if kind == "signer" else chk_places
            x = x if (x in pool and x in on) else next(s for s in pool if s in on)
            others = [s.seat for s in lab.checkers if s.seat != x]
            lab.set_behavior(others, "rotten")
            st = misstally.statements(lab, h, accused=[x])
            lab.set_behavior(others, "honest")
        lab.tally_send(h, st)
        heads.append(h)
    e = lab.roster.current()
    named = []
    if early and answer_on:
        named += lab.tally_answer(e)
    at_close = lab.tally_close(e)
    before = sum(len(v) for u, v in at_close.items() if u == x)
    n0 = len(named)
    removed = lab.tally_epoch(e)
    after = len(lab.roster.tally_book.proven(e).get(x, []))
    return x, before, after, n0, removed

def t_framed():
    x, before, after, _n, removed = run("signer", True)
    check("framed.signer_answer_strikes_proof", before == 1 and after == 0 and x not in removed,
          f"proven at close {before}, after answers {after}, removed {x in removed}")
    x, before, after, _n, removed = run("signer", False)
    check("framed.signer_removed_with_switch_off_as_before", before == 1 and after == 1 and x in removed,
          f"proven {before} then {after}, removed {x in removed}")

def t_early():
    x, before, after, n, removed = run("signer", True, early=True)
    check("early.answer_before_close_drops_statements", n >= 31 and before == 0 and after == 0 and x not in removed,
          f"{n} statements dropped before the close; proven {before}; removed {x in removed}")

def t_checker():
    x, before, after, _n, removed = run("checker", True)
    check("checker.kept_approval_strikes_proof", before == 1 and after == 0 and x not in removed,
          f"proven at close {before}, after answers {after}, removed {x in removed}")

def t_true():
    x, before, after, _n, removed = run("silent", True)
    check("true.silent_seat_shows_nothing_proofs_stand", before == 1 and after == 1 and x in removed,
          f"proven {before} then {after}, removed {x in removed}")

def t_late():
    x, before, after, _n, removed = run("late", True)
    check("late.no_signature_added_afterwards", before == 1 and after == 1 and x in removed,
          f"proven {before} then {after}, removed {x in removed}")

def t_intro126_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(tally_answer=False)), ("on", {})):
        P = default_params(**kw)
        lab = Lab(P, seats=400, seed=51)
        arms[arm] = (P, lab, lab.open_account("a", 90_000_000), lab.open_account("b", 0))
    tp, tf = {"off": [], "on": []}, {"off": [], "on": []}
    heads = []
    for i in range(n + 1):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = arms[arm]
            h = a.head
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}])
            d1 = time.perf_counter() - t
            t = time.perf_counter()
            c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
            d2 = time.perf_counter() - t
            assert acceptance_ok(P, lab.roster, c2) is None
            if arm == "on":
                heads.append(h)
            if i >= 1:
                tp[arm].append(d1)
                tf[arm].append(d2)
    P, lab = arms["on"][0], arms["on"][1]
    for h in heads:
        lab.tally_send(h)
    e = lab.roster.current()
    proven = lab.tally_close(e)
    t = time.perf_counter()
    named = lab.tally_answer(e)
    ta = time.perf_counter() - t
    check("intro126.honest_path_nothing_proven_nothing_answered", P.tally_answer and not proven and not named,
          f"{len(heads)} payments tallied: proven {len(proven)}, named {len(named)}, answers {ta * 1000:.1f} ms")
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_framed, t_early, t_checker, t_true, t_late, t_intro126_latency):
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
    json.dump({"test": "gapA_tally_answer_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
