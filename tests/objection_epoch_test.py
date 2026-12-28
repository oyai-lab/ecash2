import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, Refused, Stall, seed_preset, accept_msg, verifier_places, at_epoch,
                         key_epoch, body_digest, owner_msg, acceptance_ok, objection_msg, objection_sign,
                         objection_sig_ok, record_objection, EPOCH_BYTES)
from seed_sampled_test import corrupt

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "objection_epoch_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(on):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                objection_stop=True, sign_epoch=True, objection_epoch=on))

def bad_run(on, seed):
    P = P_of(on)
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    lab.roster.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    cert = a.collect(x)
    e = key_epoch(P, lab.roster, cert.body)
    vps = verifier_places(P, lab.roster, cert.spent_head())
    honest = vps[0]
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    try:
        a.acceptance(cert)
        refused, why = False, "accepted"
    except (Refused, Stall) as ex:
        refused, why = True, str(ex)[:120]
    full = dict(cert.accept or {})
    for s in vps:
        if s != honest:
            full[s] = lab.net.checkers[s]._sk(e).sign(accept_msg(cert.digest())).signature.hex()
    cert.accept = full
    return P, lab, cert, vps, honest, refused, why, acceptance_ok(P, lab.roster, cert)

def fresh_roster_objected(lab):
    for k in ("objected", "objection_sigs"):
        lab.roster.__dict__.pop(k, None)

def main():
    from ecash2.core import default_params
    check("params.off_by_default_on_in_intro126", Params().objection_epoch is False and
          default_params().objection_epoch is True)
    for bad in (dict(objection_epoch=True),
                seed_preset("c32", signer_no_proof=True, objection_epoch=True)):
        try:
            Params(**bad)
            check(f"params.refuses_without_objection_stop {len(bad)}", False, "accepted")
        except ValueError as e:
            check(f"params.refuses_without_objection_stop {len(bad)}", "objection_epoch" in str(e), e)

    P, lab, cert, vps, honest, refused, why, ok = bad_run(True, 41)
    got = getattr(lab.roster, "objection_sigs", {}).get(cert.digest().hex())
    es = int.from_bytes(bytes.fromhex(got[1])[64:], "big") if got else None
    check("stop.objection_recorded_signed_with_epoch", got is not None and got[0] == honest and
          es == lab.roster.current() and objection_sig_ok(P, lab.roster, cert, honest, got[1]), f"epoch {es}")
    check("stop.refused_at_acceptance_and_by_acceptance_ok", refused and ok is not None, f"{why}; {ok}")

    fresh_roster_objected(lab)
    bd, R = cert.digest(), lab.roster
    outside = next(s for s in R.epochs[R.current()] if s not in vps)
    ch_in, ch_out = lab.net.checkers[honest], lab.net.checkers[outside]
    other = lab.net.checkers[vps[1]]
    cases = {
        "unsigned": (honest, None),
        "seat_without_checker_place": (outside, objection_sign(P, R, ch_out.sk, bd, outside)),
        "signed_by_another_seats_key": (honest, objection_sign(P, R, other.sk, bd, honest)),
        "epoch_outside_window": (honest, (ch_in.sk.sign(at_epoch(objection_msg(bd, honest), R.current() + 1)).signature
                                          + (R.current() + 1).to_bytes(EPOCH_BYTES, "big")).hex()),
    }
    for name, (seat, sig) in cases.items():
        check(f"forged.{name}_not_counted", not record_objection(P, R, cert, seat, sig) and
              not getattr(R, "objected", {}))
    good = objection_sign(P, R, ch_in.sk, bd, honest)
    check("forged.control_valid_one_counted", record_objection(P, R, cert, honest, good))

    lab2 = Lab(P, seats=120, seed=43, stake=22_000_000)
    a, b = lab2.open_account("a", 9_000_000), lab2.open_account("b", 0)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    s0 = verifier_places(P, lab2.roster, c.spent_head())[0]
    sig = objection_sign(P, lab2.roster, lab2.net.checkers[s0].sk, c.digest(), s0)
    check("frame.valid_objection_on_honest_payment_records_nothing",
          objection_sig_ok(P, lab2.roster, c, s0, sig) and not record_objection(P, lab2.roster, c, s0, sig) and
          not getattr(lab2.roster, "objected", {}))

    P0, lab0, cert0, *_ , ok0 = bad_run(False, 41)
    check("asbuilt.unsigned_objection_counted_with_switch_off",
          bool(getattr(lab0.roster, "objected", {})) and not getattr(lab0.roster, "objection_sigs", {}) and
          ok0 is not None)

def intro126_and_latency(n=4):
    arms = {}
    for arm, on in (("off", False), ("on", True)):
        P = Params(**seed_preset("intro126", objection_epoch=on))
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
    P, lab = arms["on"][0], arms["on"][1]
    check("intro126.honest_pay_and_fold_nothing_recorded", not getattr(lab.roster, "objected", {}) and
          P.objection_epoch and P.sign_epoch and P.objection_stop)
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm]),
                 "pay_max_s": max(tp[arm]), "fold_max_s": max(tf[arm])} for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.measured", True, f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (main, intro126_and_latency):
    try:
        f()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".ran", False, repr(e))
n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as fh:
    json.dump({"test": "objection_epoch_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
