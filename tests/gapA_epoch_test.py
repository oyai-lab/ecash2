import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, Refused, Stall, Silent, seed_preset, default_params, verifier_places,
                         signer_places, key_epoch, body_digest, owner_msg, acceptance_ok, passon_settle, passon_hand,
                         acc_sign, refuse2_sign, refuse2_sig_ok, EPOCH_BYTES)
from seed_sampled_test import corrupt
import gapA_latency as _lat

RES, T0, TIMES = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "gapA_epoch_test.json")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(on, **more):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                early_check=True, objection_stop=True, checker_passon=True, sign_epoch=True,
                                objection_epoch=True, passon_epoch=on, **more))

def t_params():
    D, P0 = default_params(), Params()
    check("params.off_in_Params_on_in_intro126", not P0.passon_epoch and not P0.refuse_epoch and D.passon_epoch and
          D.refuse_epoch)
    bad = 0
    for kw in (dict(passon_epoch=True), dict(refuse_epoch=True)):
        try:
            Params(**seed_preset("c32", **kw))
        except ValueError:
            bad += 1
    check("params.need_checker_passon_and_payer_convict", bad == 2, bad)
    E = default_params(passon_epoch=False, refuse_epoch=False)
    check("params.earlier_intro126_by_override", not E.passon_epoch and not E.refuse_epoch)

def showing_done(P, r, x, hands):

    k, end = body_digest(x.body).hex(), time.monotonic() + P.passon_cap
    while time.monotonic() < end:
        evs = list((getattr(r, "passon_flight", {}) or {}).get(k, ()))
        if len(evs) >= hands and all(ev.is_set() for ev in evs):
            return
        time.sleep(0.01)

def run(on, shower, seed=41):

    P = P_of(on)
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    r = lab.roster
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    r.slot_wait(a.head["round"] + 1)
    e = r.current()
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=e + 1)
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    head = x.spent_head()
    vps = verifier_places(P, r, head)
    honest = vps[0]
    info = {"switch": on, "shower": shower, "epoch_at_showing": e, "new_head_epoch": x.body["new_head"]["epoch"]}
    h0 = getattr(r, "passon_hands", 0)
    if shower == "signer":
        s0 = next(s for s in signer_places(P, r, head) if lab.net.checkers[s].behavior == "honest")
        try:
            lab.net.checkers[s0]._sign(x)
            info["first_signer"] = "signed"
        except (Refused, Silent, Stall) as ex:
            info["first_signer"] = "refused: " + str(ex)[:90]
    else:
        passon_hand(P, r, lab.net, x, body_digest(x.body), head)
    info["hands_at_showing"] = getattr(r, "passon_hands", 0) - h0
    showing_done(P, r, x, info["hands_at_showing"])
    passon_settle(P, r, x)
    info["objections_at_showing"] = len(getattr(r, "objected", {}) or {})
    lab.tick()
    lab.set_behavior([s for s in vps if s != honest], "rotten")
    try:
        cert = a.collect(x)
    except (Refused, Stall) as ex:
        info["collect"] = "refused: " + str(ex)[:120]
        return info, "collect refused"
    info["epoch_at_gathering"] = r.current()
    info["flights_filed"] = len((getattr(r, "passon_flight", {}) or {}).get(body_digest(x.body).hex(), ()))
    passon_settle(P, r, cert)
    rec = dict(getattr(r, "objection_sigs", {}) or {})
    info["objected"] = bool(getattr(r, "objected", {}))
    if rec:
        info["objection_epoch_named"] = int.from_bytes(bytes.fromhex(list(rec.values())[0][1])[64:], "big")
    k = key_epoch(P, r, cert.body)
    cert.accept = {s: acc_sign(P, r, lab.net.checkers[s]._sk(k), cert.digest()) for s in vps if s != honest}
    why = acceptance_ok(P, r, cert)
    info["acceptance_ok"] = "ACCEPTED" if why is None else "refused: " + str(why)[:100]
    return info, why

def t_signer():
    info, why = run(True, "signer")
    check("signer.epoch_check_before_passon_no_hand_then_stopped",
          info.get("first_signer", "").startswith("refused") and info["hands_at_showing"] == 0 and
          why is not None and info.get("objected"), info)

def t_rotten():
    info, why = run(True, "rotten")
    check("rotten.early_passon_checked_again_in_gathering_epoch_stopped", why is not None and info.get("objected") and
          info.get("objection_epoch_named") == info.get("epoch_at_gathering"), info)
    check("rotten.flights_filed_where_the_judge_waits", info.get("flights_filed", 0) >= 1, info.get("flights_filed"))
    info, why = run(False, "rotten")
    check("rotten.switch_off_reproduces_model_58_finding", why is None and not info.get("objected"), info)

def t_refuse():
    for on in (True, False):
        P = Params(**seed_preset("c32", payer_convict=True, refuse_epoch=on))
        lab = Lab(P, seats=120, seed=43)
        r = lab.roster
        a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
        cert = a.pay([{"payee": b.account, "amount": 1_000}])
        seat = verifier_places(P, r, cert.spent_head())[0]
        c = lab.net.checkers[seat]
        acct, did, bd = cert.spent_head()["account"], b"\x01" * 32, cert.digest()
        ke = key_epoch(P, r, cert.body)
        sig = refuse2_sign(P, r, c._sk, ke, acct, did, bd, seat)
        ok = refuse2_sig_ok(P, r, cert, seat, acct, did, bd, sig)
        raw = bytes.fromhex(sig)
        other = refuse2_sig_ok(P, r, cert, seat, acct, did, bd, (raw[:-1] + bytes([raw[-1] ^ 1])).hex())
        wrong_seat = refuse2_sig_ok(P, r, cert, verifier_places(P, r, cert.spent_head())[1], acct, did, bd, sig)
        if on:
            es = int.from_bytes(raw[64:], "big")
            far = r.current() + 5
            far_sig = (c._sk(r.current()).sign(b"x").signature + far.to_bytes(EPOCH_BYTES, "big")).hex()
            out_of_window = refuse2_sig_ok(P, r, cert, seat, acct, did, bd, far_sig)
            check("refuse.on_names_epoch_checks_and_refuses_altered_or_out_of_window",
                  ok and not other and not wrong_seat and not out_of_window and len(raw) == 64 + EPOCH_BYTES and
                  es == r.current(), (ok, other, wrong_seat, out_of_window, es))
        else:
            check("refuse.off_as_before_no_epoch", ok and not other and not wrong_seat and len(raw) == 64,
                  (ok, other, wrong_seat, len(raw)))

def t_intro126_latency(n=N):
    arms = {}
    for arm, kw in (("off", dict(passon_epoch=False, refuse_epoch=False)), ("on", {})):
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
    check("intro126.honest_pay_and_fold_nothing_recorded", P.passon_epoch and P.refuse_epoch and
          not getattr(lab.roster, "objected", {}))
    out = {arm: {"pay_median_s": statistics.median(tp[arm]), "fold_median_s": statistics.median(tf[arm])}
           for arm in tp}
    rp = out["on"]["pay_median_s"] / out["off"]["pay_median_s"]
    rf = out["on"]["fold_median_s"] / out["off"]["fold_median_s"]
    out.update(ratio_pay=rp, ratio_fold=rf, n_an_arm=n)
    TIMES["latency"] = out
    check("latency.within_10_percent", rp <= 1.10 and rf <= 1.10,
          f"pay {rp:.3f}, fold {rf:.3f} of off ({n} an arm, interleaved, MEASURED)")

for f in (t_params, t_refuse, t_signer, t_rotten, t_intro126_latency):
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
    json.dump({"test": "gapA_epoch_test", "pass": n_ok, "of": len(RES), "checks": RES, "times": TIMES,
               "basis": "MEASURED, 2-core lab, one process", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
