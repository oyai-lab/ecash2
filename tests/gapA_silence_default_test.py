import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally
from ecash2.core import Lab, Params, seed_preset, default_params, acceptance_ok

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_silence_default_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 4

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def t_params():
    D, P0 = default_params(), Params()
    check("params.default_pause_2_no_burn", D.silence_policy == "pause" and D.pause_epochs == 2 and D.pause_burn == 0
          and D.miss_tally, (D.silence_policy, D.pause_epochs, D.pause_burn))
    check("params.off_unchanged", P0.silence_policy == "")
    check("params.earlier_intro126_by_override", default_params(silence_policy="").silence_policy == "")
    check("params.without_miss_tally_builds_policy_off", default_params(miss_tally=False).silence_policy == "")
    try:
        Params(**seed_preset("intro126", miss_tally=False, silence_policy="pause"))
        check("params.asked_without_miss_tally_refused", False)
    except ValueError:
        check("params.asked_without_miss_tally_refused", True)

def setup(P, seed=41, k=6):
    lab = Lab(P, seats=160, seed=seed)
    heads = []
    for i in range(k):
        a = lab.open_account(f"p{i}", 2_000_000)
        lab.roster.slot_wait(a.head["round"] + 1)
        heads.append(a.head)
    seats = [c.seat for c in lab.checkers]
    cnt = {s: sum(1 for h in heads if misstally.jury_of(P, lab.roster, h, s) is not None) for s in seats}
    x = max(seats, key=lambda s: (cnt[s], s))
    lab.set_behavior([x], "silent")
    for h in heads:
        lab.tally_send(h)
    lab.set_behavior([x], "honest")
    e = lab.roster.current()
    lab.tally_close(e)
    return lab, x, e, cnt[x]

def rules(**kw):

    D = default_params(**kw)
    return Params(**seed_preset("c32", miss_tally=True, silence_policy=D.silence_policy, pause_epochs=D.pause_epochs,
                                pause_burn=D.pause_burn))

def t_pause():
    P = rules()
    lab, x, e, n = setup(P)
    R = lab.roster
    pen = misstally.penalized(P, R, e)
    if not pen:
        check("pause.node_proven", False, f"{n} juries; nothing proven")
        return
    key0, stake0 = R.epochs[e][x], R.stake.get(x, 0)
    out_seats = {s for s in R.epochs[e] if (misstally.node_key(R, e, s) if P.distinct_nodes else s) in pen}
    others = {s: R.stake.get(s, 0) for s in R.epochs[e] if s not in out_seats}
    shares = misstally.toll_shares(P, R, e, 1_000_000)
    gone = lab.tally_epoch(e)
    out1 = x not in R.epochs[-1]
    gone2 = lab.tally_epoch()
    out2 = x not in R.epochs[-1]
    lab.tally_epoch()
    back = R.epochs[-1].get(x) == key0
    check("pause.out_two_epochs_then_back_on_same_key", x in gone and gone2 == [] and out1 and out2 and back,
          f"{n} juries, proven; out at {e + 1}, {e + 2}; back at {R.current()} on its key {back}")
    ux = misstally.node_key(R, e, x) if P.distinct_nodes else x
    check("pause.no_toll_whole_stake_kept", ux not in shares and R.stake.get(x, 0) == stake0, f"stake {R.stake.get(x, 0)}")
    check("pause.no_other_seat_touched", all(R.stake.get(s, 0) == v for s, v in others.items()) and
          all(s in R.epochs[-1] for s in others), len(others))

def t_earlier():
    P = rules(silence_policy="")
    lab, x, e, _ = setup(P)
    R = lab.roster
    gone = lab.tally_epoch(e)
    for _ in range(3):
        lab.tally_epoch()
    check("earlier.seat_lost_not_back", x in gone and x not in R.epochs[-1], f"epoch now {R.current()}")

def t_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(silence_policy="")), ("on", {})):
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
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, medians, MEASURED)")

ONLY = [x for x in sys.argv[1:] if not x.isdigit()]
for f in [g for g in (t_params, t_pause, t_earlier, t_latency) if not ONLY or g.__name__ in ONLY]:
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".raised", False, repr(e))
passed = sum(x["pass"] for x in RES)
print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
if not ONLY:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"test": "gapA_silence_default_test", "passed": passed, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab", "internal": True}, open(OUT, "w"), indent=1)
sys.exit(0 if passed == len(RES) else 1)
