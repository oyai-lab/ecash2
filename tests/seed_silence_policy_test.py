import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally
from ecash2.core import Lab, Params, seed_preset

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_silence_policy_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PT(**more):
    kw = dict(miss_tally=True)
    kw.update(more)
    return Params(**seed_preset("c32", **kw))

def slots(lab, k, tag):
    out = []
    for i in range(k):
        a = lab.open_account(f"{tag}{i}", 2_000_000)
        lab.roster.slot_wait(a.head["round"] + 1)
        out.append(a.head)
    return out

def setup(P, seed=41, k=6):

    lab = Lab(P, seats=160, seed=seed)
    heads = slots(lab, k, "p")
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

def t_params():
    check("params.off_by_default", Params().silence_policy == "")
    bad = [dict(silence_policy="pause"), dict(miss_tally=True, silence_policy="fine"),
           dict(miss_tally=True, silence_policy="pause", pause_epochs=0),
           dict(miss_tally=True, silence_policy="expel", stake_return=1.5)]
    ok = True
    for b in bad:
        try:
            Params(**seed_preset("c32", **b))
            ok = False
        except ValueError:
            pass
    check("params.needs_miss_tally_and_ranges", ok)

def t_pause():
    P = PT(silence_policy="pause", pause_epochs=2)
    lab, x, e, n = setup(P)
    R = lab.roster
    key0, stake0 = R.epochs[e][x], R.stake.get(x, 0)
    others = {s: R.stake.get(s, 0) for s in R.epochs[e] if s != x}
    shares = misstally.toll_shares(P, R, e, 1_000_000)
    gone = lab.tally_epoch(e)
    out1 = x not in R.epochs[-1]
    gone2 = lab.tally_epoch()
    out2 = x not in R.epochs[-1]
    lab.tally_epoch()
    back = R.epochs[-1].get(x) == key0
    check("pause.out_for_pause_epochs_then_back_on_same_key", gone == [x] and gone2 == [] and out1 and out2 and back,
          f"{n} proven misses; out at {e + 1}, {e + 2}; back at {R.current()} with its key {back}")
    check("pause.no_toll_stake_kept", x not in shares and R.stake.get(x, 0) == stake0, f"stake {R.stake.get(x, 0)}")
    check("honest.no_other_seat_touched", all(R.stake.get(s, 0) == v for s, v in others.items()) and
          all(s in R.epochs[-1] for s in others), len(others))
    P2 = PT(silence_policy="pause", pause_epochs=1, pause_burn=0.25)
    lab2, x2, e2, _ = setup(P2, seed=43)
    s0 = lab2.roster.stake.get(x2, 0)
    b0 = lab2.roster.burned
    lab2.tally_epoch(e2)
    s1 = lab2.roster.stake.get(x2, 0)
    check("pause.pause_burn_share", s1 == s0 - int(s0 * 0.25) and lab2.roster.burned - b0 == int(s0 * 0.25),
          f"stake {s0} -> {s1}")
    lab2.tally_epoch()
    check("pause.one_epoch_pause_back", x2 in lab2.roster.epochs[-1])

def t_expel():
    P = PT(silence_policy="expel", stake_return=0.5)
    lab, x, e, _ = setup(P, seed=47)
    R = lab.roster
    s0, b0 = R.stake.get(x, 0), R.burned
    gone = lab.tally_epoch(e)
    for _ in range(3):
        lab.tally_epoch()
    check("expel.out_for_good", gone == [x] and x not in R.epochs[-1], f"epoch now {R.current()}")
    back = R.__dict__.get("returned", {}).get(x, 0)
    check("expel.stake_return_given_back_rest_burned", R.stake.get(x, 0) == 0 and back == int(s0 * 0.5) and
          R.burned - b0 == s0 - back, f"stake {s0}: returned {back}, burned {R.burned - b0}")

def t_linear():

    rows = []
    for k in (4, 8, 16):
        P = PT(silence_policy="pause")
        lab, x, e, n = setup(P, seed=53, k=k)
        t = time.perf_counter()
        misstally.policy(P, lab.roster, e)
        dt = time.perf_counter() - t
        rows.append((k, n, round(dt * 1000, 3)))
    ratio = rows[-1][2] / max(rows[0][2], 1e-6)
    check("linear.policy_step_not_per_payment", ratio < 2.0,
          f"(payments tallied, proven misses, policy ms): {rows}; 16 against 4 payments x{ratio:.2f} (MEASURED)")

if __name__ == "__main__":
    for t in (t_params, t_pause, t_expel, t_linear):
        try:
            t()
        except Exception as ex:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(ex).__name__}: {ex}")
    n = sum(r["pass"] for r in RES)
    print(f"{n} of {len(RES)} passed in {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"test": "seed_silence_policy_test", "passed": n, "of": len(RES), "seconds": round(time.time() - T0, 1),
                   "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)
