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
                         passon_settle, at_epoch, EPOCH_BYTES, take_epoch_of)
from seed_sampled_test import corrupt
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_take_head_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 8

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:600]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(head, **kw):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                early_check=True, objection_stop=True, checker_passon=True, sign_epoch=True,
                                objection_epoch=True, passon_epoch=True, take_epoch=True, take_head=head, **kw))

def world(head, seed=41, **kw):
    P = P_of(head, **kw)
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

def named_epoch(r):
    rec = dict(getattr(r, "objection_sigs", {}) or {})
    return int.from_bytes(bytes.fromhex(list(rec.values())[0][1])[64:], "big") if rec else None

def t_params():
    D, P0 = default_params(), Params()
    check("params.off_in_Params_on_in_intro126", not P0.take_head and D.take_head and D.take_epoch)
    try:
        Params(take_head=1)
        check("params.must_be_bool", False)
    except ValueError:
        check("params.must_be_bool", True)
    Pn = default_params(take_epoch=False)
    class Clock:
        def current(self):
            return 5
    bd = {"new_head": {"epoch": 3}}
    check("params.inert_without_take_epoch", Pn.take_head and not Pn.take_epoch and
          take_epoch_of(Pn, Clock(), bd) == 5 and take_epoch_of(default_params(), Clock(), bd) == 3)
    check("params.earlier_intro126_by_override", not default_params(take_head=False).take_head)

def t_epoch():

    P, lab, a, b = world(True)
    r = lab.roster
    ne = r.current()
    x = false_body(a, b, ne)
    got = [take_epoch_of(P, r, x.body)]
    lab.tick()
    got.append(take_epoch_of(P, r, x.body))
    lab.tick()
    got.append(take_epoch_of(P, r, x.body))
    P0 = P_of(False)
    check("epoch.head_names_new_head_epoch_whatever_the_clock", got == [ne] * 3 and
          take_epoch_of(P0, r, x.body) == r.current() == ne + 2, {"new_head": ne, "named": got, "now": r.current()})
    y = false_body(a, b, r.current() + 1)
    check("epoch.no_clock_guard_body_ahead_names_its_epoch", take_epoch_of(P, r, y.body) == r.current() + 1)
    behind = Lagged(r, -1)
    z = false_body(a, b, r.current())
    check("epoch.clock_behind_names_new_head_epoch", take_epoch_of(P, behind, z.body) == r.current() and
          take_epoch_of(P_of(False), behind, z.body) == r.current() - 1)

class Lagged:

    def __init__(self, r, lag):
        self._r, self._lag = r, lag

    def current(self):
        return self._r.current() + self._lag

    def __getattr__(self, k):
        return getattr(self._r, k)

def behind(lag, guard=False):

    P, lab, a, b = world(True)
    r = lab.roster
    lab.tick()
    ne = r.current()
    x = false_body(a, b, ne)
    vps = verifier_places(P, r, x.spent_head())
    honest = vps[0]
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    TL = threading.local()
    orig_take, orig_teo = core.Checker.passon_take, core.take_epoch_of
    done = threading.Event()

    def take(self, req, bd):
        if self.seat == honest:
            TL.on = True
            try:
                return orig_take(self, req, bd)
            finally:
                TL.on = False
                done.set()
        return orig_take(self, req, bd)

    def teo(P_, roster, body):
        if not getattr(TL, "on", False):
            return orig_teo(P_, roster, body)
        lr = Lagged(roster, lag)
        v = orig_teo(P_, lr, body)
        return lr.current() if guard and v > lr.current() else v

    core.Checker.passon_take, core.take_epoch_of = take, teo
    try:
        try:
            cert = a.collect(x)
        except (Refused, Stall) as ex:
            return ne, None, "collect refused: " + str(ex)[:100]
        done.wait(300)
        passon_settle(P, r, cert)
    finally:
        core.Checker.passon_take, core.take_epoch_of = orig_take, orig_teo
    cert.accept = rotten_approvals(P, lab, cert, vps, honest, r.current())
    return ne, named_epoch(r), acceptance_ok(P, r, cert)

def t_behind():

    for lag, nm in ((-1, "behind"), (0, "in_step"), (1, "ahead")):
        ne, named, why = behind(lag)
        check("behind.model75_" + nm + "_stopped_names_new_head", why is not None and named in (ne, None) and
              (named == ne or str(why).startswith("collect")), {"new_head": ne, "named": named, "why": str(why)[:100]})
    ne, named, why = behind(-1, guard=True)
    check("behind.control_guard_as_built_clock_behind_ACCEPTED", why is None and named in (None, ne - 1),
          {"new_head": ne, "named": named, "why": str(why)[:100]})

def transit(head, turn, **kw):

    P, lab, a, b = world(head, **kw)
    r = lab.roster
    ne = r.current()
    x = false_body(a, b, ne)
    vps = verifier_places(P, r, x.spent_head())
    honest = vps[0]
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    lab.tick(P.epoch_grace)
    eg = r.current()
    info = {"take_head": head, "new_head_epoch": ne, "epoch_at_gathering": eg, "turn_in_transit": turn}
    orig = core.Checker.passon_take
    deliver, done, taken = threading.Event(), threading.Event(), {}

    def held(self, req, bd):
        if self.seat == honest:
            deliver.wait(300)
            taken.setdefault("clock_at_take", self.roster.current())
            try:
                return orig(self, req, bd)
            finally:
                done.set()
        return orig(self, req, bd)
    core.Checker.passon_take = held
    try:
        try:
            cert = a.collect(x)
        except (Refused, Stall) as ex:
            info["collect"] = "refused: " + str(ex)[:120]
            return info, "collect refused"
        if turn:
            lab.tick()
        deliver.set()
        done.wait(300)
        passon_settle(P, r, cert)
    finally:
        deliver.set()
        core.Checker.passon_take = orig
    info.update(taken)
    info["epoch_at_judging"] = r.current()
    info["objected"] = bool(getattr(r, "objected", {}))
    info["objection_epoch_named"] = named_epoch(r)
    cert.accept = rotten_approvals(P, lab, cert, vps, honest, eg)
    why = acceptance_ok(P, r, cert)
    info["acceptance_ok"] = "ACCEPTED" if why is None else "refused: " + str(why)[:100]
    return info, why

def t_transit():
    info, why = transit(False, True)
    check("transit.take_epoch_alone_reproduces_model74_accepted", why is None and not info["objected"], info)
    info, why = transit(True, True)
    check("transit.head_stopped_objection_names_new_head_epoch", why is not None and info["objected"] and
          info["objection_epoch_named"] == info["new_head_epoch"] and
          info["clock_at_take"] == info["epoch_at_gathering"] + 1, info)
    for head in (False, True):
        info, why = transit(head, False)
        check(f"transit.no_turn_stopped_head_{'on' if head else 'off'}", why is not None and info["objected"], info)

def t_cross():

    P, lab, a, b = world(True)
    r = lab.roster
    ne = r.current()
    x = false_body(a, b, ne)
    vps = verifier_places(P, r, x.spent_head())
    honest = vps[0]
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    lab.tick(P.epoch_grace)
    eg = r.current()
    osign, go = core.objection_sign, threading.Event()

    def late_sign(*args):
        if args[4] == honest:
            go.wait(300)
        return osign(*args)
    core.objection_sign = late_sign
    try:
        try:
            cert = a.collect(x)
        except (Refused, Stall) as ex:
            check("cross.model73_stopped_with_head", False, "collect refused: " + str(ex)[:120])
            return
        lab.tick()
        go.set()
        passon_settle(P, r, cert)
    finally:
        go.set()
        core.objection_sign = osign
    cert.accept = rotten_approvals(P, lab, cert, vps, honest, eg)
    why = acceptance_ok(P, r, cert)
    check("cross.model73_stopped_with_head", why is not None and named_epoch(r) == ne,
          {"why": str(why)[:100], "named": named_epoch(r), "new_head": ne})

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
    for arm, kw in (("off", dict(take_head=False)), ("on", {})):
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
    check("intro126.honest_pay_and_fold_nothing_recorded", P.take_head and not getattr(lab.roster, "objected", {}))
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_epoch, t_behind, t_transit, t_cross, t_ahead, t_honest, t_intro126_latency):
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
    json.dump({"test": "gapA_take_head_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
