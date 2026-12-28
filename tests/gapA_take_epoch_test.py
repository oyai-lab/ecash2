import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ecash2.core as core
from ecash2.core import (Lab, Params, Refused, Stall, Silent, seed_preset, default_params, accept_msg,
                         verifier_places, signer_places, key_epoch, body_digest, owner_msg, acceptance_ok,
                         passon_settle, at_epoch, EPOCH_BYTES)
from seed_sampled_test import corrupt
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_take_epoch_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 8

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:600]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(take, pe=True):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                early_check=True, objection_stop=True, checker_passon=True, sign_epoch=True,
                                objection_epoch=True, passon_epoch=pe, take_epoch=take))

def world(take, pe=True, seed=41):
    P = P_of(take, pe)
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    lab.roster.slot_wait(a.head["round"] + 1)
    return P, lab, a, b

def false_body(a, b, epoch):
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=epoch)
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    return x

def rotten_approvals(P, lab, cert, vps, honest, es):
    k, full = key_epoch(P, lab.roster, cert.body), {}
    for s in vps:
        if s != honest:
            sk = lab.net.checkers[s]._sk(k)
            full[s] = (sk.sign(at_epoch(accept_msg(cert.digest()), es)).signature +
                       es.to_bytes(EPOCH_BYTES, "big")).hex()
    return full

def t_params():
    D, P0 = default_params(), Params()
    check("params.off_in_Params_on_in_intro126", not P0.take_epoch and D.take_epoch)
    try:
        Params(take_epoch=1)
        check("params.must_be_bool", False)
    except ValueError:
        check("params.must_be_bool", True)
    P = Params(**seed_preset("c32", take_epoch=True))
    check("params.inert_without_objection_epoch", P.take_epoch and not P.objection_epoch)
    check("params.earlier_intro126_by_override", not default_params(take_epoch=False).take_epoch)

def cross(take, turn):

    P, lab, a, b = world(take)
    r = lab.roster
    ne = r.current()
    x = false_body(a, b, ne)
    vps = verifier_places(P, r, x.spent_head())
    honest = vps[0]
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    lab.tick(P.epoch_grace)
    eg = r.current()
    info = {"take_epoch": take, "new_head_epoch": ne, "epoch_at_gathering": eg, "turn_inside_check": turn}
    taken, orig = {}, core.Checker.passon_take

    def spy(self, req, bd):
        taken.setdefault(self.seat, self.roster.current())
        return orig(self, req, bd)
    osign, go = core.objection_sign, threading.Event()

    def late_sign(*args):
        if turn and args[4] == honest:
            go.wait(300)
        return osign(*args)
    core.Checker.passon_take, core.objection_sign = spy, late_sign
    try:
        try:
            cert = a.collect(x)
        except (Refused, Stall) as ex:
            info["collect"] = "refused: " + str(ex)[:120]
            return info, "collect refused"
        if turn:
            lab.tick()
            go.set()
        passon_settle(P, r, cert)
    finally:
        go.set()
        core.Checker.passon_take, core.objection_sign = orig, osign
    info["epoch_at_judging"] = r.current()
    info["honest_take_epoch"] = taken.get(honest)
    rec = dict(getattr(r, "objection_sigs", {}) or {})
    info["objected"] = bool(getattr(r, "objected", {}))
    if rec:
        info["objection_epoch_named"] = int.from_bytes(bytes.fromhex(list(rec.values())[0][1])[64:], "big")
    cert.accept = rotten_approvals(P, lab, cert, vps, honest, eg)
    why = acceptance_ok(P, r, cert)
    info["acceptance_ok"] = "ACCEPTED" if why is None else "refused: " + str(why)[:100]
    return info, why

def t_cross():
    info, why = cross(False, True)
    check("cross.off_reproduces_model73_accepted", why is None and not info["objected"], info)
    info, why = cross(True, True)
    check("cross.on_stopped_objection_names_take_epoch", why is not None and info["objected"] and
          info.get("objection_epoch_named") == info["honest_take_epoch"] == info["epoch_at_gathering"] and
          info["epoch_at_judging"] == info["epoch_at_gathering"] + 1, info)

def t_noturn():
    for take in (False, True):
        info, why = cross(take, False)
        check(f"noturn.stopped_take_{'on' if take else 'off'}", why is not None and info["objected"], info)

def t_ahead():

    P, lab, a, b = world(True)
    r = lab.roster
    e = r.current()
    x = false_body(a, b, e + 1)
    vps = verifier_places(P, r, x.spent_head())
    honest = vps[0]
    s0 = next(s for s in signer_places(P, r, x.spent_head()) if lab.net.checkers[s].behavior == "honest")
    try:
        lab.net.checkers[s0]._sign(x)
    except (Refused, Silent, Stall):
        pass
    passon_settle(P, r, x)
    lab.tick()
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    try:
        cert = a.collect(x)
    except (Refused, Stall) as ex:
        check("ahead.model58_stopped", True, "collect refused: " + str(ex)[:120])
        return
    passon_settle(P, r, cert)
    cert.accept = rotten_approvals(P, lab, cert, vps, honest, r.current())
    why = acceptance_ok(P, r, cert)
    check("ahead.model58_stopped", why is not None, why)

def t_honest():

    P, lab, a, b = world(True)
    lab.tick(P.epoch_grace)
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    passon_settle(P, lab.roster, c)
    lab.tick()
    why = acceptance_ok(P, lab.roster, c)
    check("honest.turn_before_judging_accepted_nothing_objected", why is None and
          not getattr(lab.roster, "objected", {}), why)

def t_intro126_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(take_epoch=False)), ("on", {})):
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
    P, lab = arms["on"][0], arms["on"][1]
    check("intro126.honest_pay_and_fold_nothing_recorded", P.take_epoch and not getattr(lab.roster, "objected", {}))
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_cross, t_noturn, t_ahead, t_honest, t_intro126_latency):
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
    json.dump({"test": "gapA_take_epoch_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
