import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ecash2.core as core
from ecash2.core import (Lab, Params, Refused, Stall, seed_preset, default_params, accept_msg,
                         verifier_places, key_epoch, body_digest, owner_msg, acceptance_ok, passon_settle,
                         at_epoch, EPOCH_BYTES, objection_sign, objection_sig_ok, objection_epochs,
                         record_objection)
from seed_sampled_test import corrupt
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_key_now_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 8
TL = threading.local()
HONEST_LOCK = threading.RLock()
_int = core._int

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:700]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(keynow, keyrot=True, **kw):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                early_check=True, objection_stop=True, checker_passon=True, sign_epoch=True,
                                objection_epoch=True, passon_epoch=True, take_epoch=True, take_head=True,
                                key_rotation=keyrot, key_now=keynow, **kw))

def world(keynow, keyrot=True, seed=41):
    P = P_of(keynow, keyrot)
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    lab.roster.slot_wait(a.head["round"] + 1)
    lab.tick()
    return P, lab, a, b

def false_body(a, b, epoch):
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=epoch)
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    return x

class Lagged:
    def __init__(self, r, lag):
        self._r, self._lag = r, lag

    def current(self):
        return self._r.current() + self._lag

    def __getattr__(self, k):
        return getattr(self._r, k)

def run(keynow, lag, keyrot=True, seed=41):

    P, lab, a, b = world(keynow, keyrot, seed)
    r = lab.roster
    ne = r.current()
    x = false_body(a, b, ne)
    vps = verifier_places(P, r, x.spent_head())
    honest = vps[0]
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    info = {"key_now": keynow, "lag": lag, "key_rotation": keyrot, "new_head_epoch": ne}
    orig = (core.Checker.passon_take, core.take_epoch_of, core.Checker.key_for, core.Checker._clock)
    done, seen = threading.Event(), {}

    def take(self, req, bd):
        if self.seat == honest:

            with HONEST_LOCK:
                TL.on = True
                sk0 = self.sk
                if lag and r.current() + lag in self.ring:
                    self.sk = self.ring[r.current() + lag]
                try:
                    return orig[0](self, req, bd)
                finally:
                    TL.on = False
                    self.sk = sk0
                    done.set()
        return orig[0](self, req, bd)

    def teo(P_, roster, body):
        if getattr(TL, "on", False):
            v = orig[1](P_, Lagged(roster, lag), body)
            seen["named"] = v
            return v
        return orig[1](P_, roster, body)

    def kf(self, e):
        if getattr(TL, "on", False) and _int(e) and e > self.roster.current() + lag:
            seen.setdefault("key_for_refused", []).append(e)
            raise core.Silent("emulated lag")
        return orig[2](self, e)

    def clk(self):
        return orig[3](self) + (lag if getattr(TL, "on", False) else 0)

    core.Checker.passon_take, core.take_epoch_of, core.Checker.key_for, core.Checker._clock = take, teo, kf, clk
    try:
        try:
            cert = a.collect(x)
        except (Refused, Stall) as ex:
            info["collect"] = "refused: " + str(ex)[:120]
            return info, "collect refused"
        done.wait(300)
        passon_settle(P, r, cert)
    finally:
        core.Checker.passon_take, core.take_epoch_of, core.Checker.key_for, core.Checker._clock = orig
    info.update(seen)
    rec = dict(getattr(r, "objection_sigs", {}) or {})
    info["objected"] = bool(getattr(r, "objected", {}))
    if rec:
        info["epochs_carried"] = objection_epochs(list(rec.values())[0][1])
    full, eg = {}, r.current()
    k = key_epoch(P, r, cert.body)
    for s in vps:
        if s != honest:
            sk = lab.net.checkers[s]._sk(k)
            full[s] = (sk.sign(at_epoch(accept_msg(cert.digest()), eg)).signature + eg.to_bytes(EPOCH_BYTES, "big")).hex()
    cert.accept = full
    why = acceptance_ok(P, r, cert)
    info["acceptance_ok"] = "ACCEPTED" if why is None else "refused: " + str(why)[:100]
    return info, why

def t_params():
    check("params.off_in_Params", Params().key_now is False)
    check("params.on_in_default_params", default_params().key_now is True)
    check("params.override_gives_earlier", default_params(key_now=False).key_now is False)
    for bad in (dict(key_now=1), dict(key_now_back=-1), dict(key_now_back=1.5)):
        try:
            Params(**bad)
            check("params.refused_" + "_".join(bad), False, bad)
        except ValueError:
            check("params.refused_" + "_".join(f"{k}{v}" for k, v in bad.items()), True)
    P = default_params()
    check("params.rotation_off_in_intro126_so_inert", not P.key_rotation)

def t_bytes():

    P1, P0 = P_of(True, keyrot=False), P_of(False, keyrot=False)
    lab = Lab(P1, seats=120, seed=43, stake=22_000_000)
    s = sorted(lab.net.checkers)[0]
    sk, bd = lab.net.checkers[s].sk, b"\x11" * 32
    o1 = objection_sign(P1, lab.roster, sk, bd, s, 0, 0)
    o0 = objection_sign(P0, lab.roster, sk, bd, s, 0)
    check("bytes.rotation_off_unchanged", o1 == o0 and len(bytes.fromhex(o1)) == 64 + EPOCH_BYTES, len(o1) // 2)

def t_behind():
    i, w = run(False, -1)
    check("behind.off_reproduces_model76_accepted", w is None and not i["objected"], i)
    i, w = run(True, -1)
    ec = i.get("epochs_carried") or (None, None)
    check("behind.on_stopped", w is not None and i["objected"], i)
    check("behind.on_names_new_head_carries_clock_key",
          ec == (i["new_head_epoch"], i["new_head_epoch"] - 1), ec)

def t_step():
    i, w = run(True, 0, seed=45)
    ec = i.get("epochs_carried") or (None, None)
    check("step.on_stopped_key_of_named_epoch", w is not None and i["objected"] and ec[0] == ec[1], i)

def t_judge():
    P, lab, a, b = world(True, seed=47)
    r = lab.roster
    ne = r.current()
    x = false_body(a, b, ne)
    vps = verifier_places(P, r, x.spent_head())
    lab.set_behavior(vps, "rotten")
    cert = a.collect(x)
    s, s2 = vps[0], vps[1]
    c, c2 = lab.net.checkers[s], lab.net.checkers[s2]
    bd = cert.digest()

    def key(ch, e):
        rk = r.key(e, ch.seat)
        return next(k for k in ch.ring.values() if k.verify_key.encode() == rk.encode())

    now = r.current()
    for ks in (ne - 1, ne):
        check(f"judge.key_of_epoch_carried_{ks}_passes",
              objection_sig_ok(P, r, cert, s, objection_sign(P, r, key(c, ks), bd, s, ne, ks)))
    check("judge.other_epochs_key_refused",
          not objection_sig_ok(P, r, cert, s, objection_sign(P, r, key(c, ne - 1), bd, s, ne, ne)))
    back = Params(**dict(P.__dict__, key_now_back=0))
    check("judge.carried_below_key_now_back_refused",
          not objection_sig_ok(back, r, cert, s, objection_sign(P, r, key(c, ne - 1), bd, s, ne, ne - 1)))
    raw = bytes.fromhex(objection_sign(P, r, key(c, now), bd, s, ne, now))
    up = raw[:64 + EPOCH_BYTES] + (now + 1).to_bytes(EPOCH_BYTES, "big")
    check("judge.carried_above_now_refused", not objection_sig_ok(P, r, cert, s, up.hex()))
    check("judge.another_seats_key_refused",
          not objection_sig_ok(P, r, cert, s, objection_sign(P, r, key(c2, ne), bd, s, ne, ne)))
    old = (key(c, ne).sign(at_epoch(core.objection_msg(bd, s), ne)).signature + ne.to_bytes(EPOCH_BYTES, "big")).hex()
    check("judge.old_form_refused_with_key_now", not objection_sig_ok(P, r, cert, s, old))
    named_out = objection_sign(P, r, key(c, now), bd, s, now + 1, now)
    check("judge.named_epoch_outside_window_refused", not objection_sig_ok(P, r, cert, s, named_out))
    TIMES["judge_epochs"] = {"new_head": ne, "now": now}

def t_frame():
    P, lab, a, b = world(True, seed=49)
    r = lab.roster
    c = a.pay([{"payee": b.account, "amount": 1_000}])
    s = verifier_places(P, r, c.spent_head())[0]
    ch = lab.net.checkers[s]
    sig = objection_sign(P, r, ch.key_for(r.current()), c.digest(), s, c.body["new_head"]["epoch"], r.current())
    check("frame.sig_holds", objection_sig_ok(P, r, c, s, sig))
    check("frame.sound_body_nothing_recorded",
          not record_objection(P, r, c, s, sig) and not getattr(r, "objected", {}))
    check("frame.honest_payment_accepted_rotation_on", acceptance_ok(P, r, c) is None)

def t_intro126_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(key_now=False)), ("on", {})):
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
    check("intro126.honest_pay_and_fold_nothing_recorded", P.key_now and not getattr(lab.roster, "objected", {}))
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

ONLY = os.environ.get("ARMS")
for f in (t_params, t_bytes, t_judge, t_frame, t_behind, t_step, t_intro126_latency):
    if ONLY and f.__name__[2:] not in ONLY.split(","):
        continue
    try:
        (_lat.run(f, RES, TIMES) if "latency" in f.__name__ else f())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f.__name__ + ".ran", False, repr(e))
n_ok = sum(r["pass"] for r in RES)
print(f"{n_ok} of {len(RES)} PASS ({time.time() - T0:.1f} s)")
if not ONLY:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump({"test": "gapA_key_now_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
                   "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
