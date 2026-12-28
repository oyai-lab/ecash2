import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import (Lab, Params, Refused, Stall, Silent, seed_preset, verifier_places,
                         signer_places, body_digest, owner_msg, acceptance_ok, passon_hand)
from seed_sampled_test import corrupt

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "passon_digests_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def P_of(dig):
    return Params(**seed_preset("c32", hidden_amounts=True, profile="coin", call_timeout=60.0, signer_no_proof=True,
                                objection_stop=True, early_check=True, checker_passon=True, echo_wait=True,
                                echo_overlap=True, pass_digests=dig))

def setup(dig, seed):
    P = P_of(dig)
    lab = Lab(P, seats=120, seed=seed, stake=22_000_000)
    a, b = lab.open_account("a", 9_000_000), lab.open_account("b", 0)
    return P, lab, a, b

def bad_run(dig, h, left_out, seed=41):
    P, lab, a, b = setup(dig, seed)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    if "round" in a.head:
        lab.roster.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    vps = verifier_places(P, lab.roster, x.spent_head())
    honest = vps[:h]
    lab.set_behavior(vps[h:], "rotten")
    try:
        cert = a.collect(x)
    except (Refused, Silent, Stall) as e:
        return {"result": "refused at the signers: " + str(getattr(e, "why", e))[:120]}
    try:
        a.acceptance(cert, avoid=tuple(honest[:left_out]))
        res = "ACCEPTED (false proof)"
    except (Refused, Stall) as e:
        res = "refused: " + str(getattr(e, "why", e))[:120]
    return {"honest": h, "left_out": left_out, "result": res,
            "acceptance_ok_after": acceptance_ok(P, lab.roster, cert) or "valid",
            "objection": bool(getattr(lab.roster, "objected", {})), "pulls": getattr(lab.roster, "passon_pulls", 0)}

def main():
    check("params.off_by_default", Params().pass_digests is False)
    for h, lo in ((6, 6), (1, 1)):
        r = bad_run(True, h, lo)
        check(f"leftout.digests_{h}_honest_{lo}_left_out_stopped", not r["result"].startswith("ACCEPTED") and
              r["acceptance_ok_after"] != "valid" and r["objection"] and r.get("pulls", 0) > 0, r)

    P, lab, a, b = setup(True, 47)
    a.pay([{"payee": b.account, "amount": 1_000_000}])
    if "round" in a.head:
        lab.roster.slot_wait(a.head["round"] + 1)
    x = a.build([{"payee": b.account, "amount": 1_000_000}], [], epoch=lab.roster.current())
    x.body["zk"]["bal"] = corrupt(x.body["zk"]["bal"], 29)
    x.owner = a.owner_sign(owner_msg(body_digest(x.body)))
    bd = body_digest(x.body)
    v = verifier_places(P, lab.roster, x.spent_head())[0]
    ch = lab.net.checkers[v]
    s1, s2 = [lab.net.checkers[s] for s in signer_places(P, lab.roster, x.spent_head())[:2]]
    s1.passon_out_keep(bd, x)
    s2.passon_out_keep(bd, x)
    lab.set_behavior([s1.seat], "silent")
    n0 = getattr(lab.roster, "passon_pulls", 0)
    r1 = ch.passon_digest(s1, bd)
    seen1 = bd.hex() in ch.__dict__.get("passon_seen", {})
    r2 = ch.passon_digest(s2, bd)
    check("withhold.nothing_from_a_withholding_sender_then_taken_from_the_next", r1 is False and not seen1 and
          r2 is True and bool(getattr(lab.roster, "objected", {})), f"{r1} {seen1} {r2}")
    r3 = ch.passon_digest(s2, bd)
    check("withhold.a_body_taken_is_not_pulled_again", r3 is False and getattr(lab.roster, "passon_pulls", 0) - n0 == 2,
          getattr(lab.roster, "passon_pulls", 0) - n0)

    out = {}
    for dig in (True, False):
        P, lab, a, b = setup(dig, 43)
        t = time.perf_counter()
        c = a.pay([{"payee": b.account, "amount": 1_000_000}])
        c2 = b.pay([], [{"kind": "credit", "cert_obj": c, "out": 0}])
        dt = time.perf_counter() - t
        vps = verifier_places(P, lab.roster, c.spent_head())
        took = sum(1 for s in vps if body_digest(c.body).hex() in lab.net.checkers[s].__dict__.get("passon_seen", {}))
        ok = acceptance_ok(P, lab.roster, c) is None and acceptance_ok(P, lab.roster, c2) is None and \
            not getattr(lab.roster, "objected", {})
        out[dig] = {"ok": ok, "took": took, "places": len(vps), "hands": getattr(lab.roster, "passon_hands", 0),
                    "pulls": getattr(lab.roster, "passon_pulls", 0),
                    "bodies": len(getattr(lab.roster, "passon_t0", {})),
                    "digest_bytes": getattr(lab.roster, "passon_digest_bytes", 0),
                    "body_bytes": len(json.dumps(c.body, default=str)), "s": round(dt, 2)}
    on, off = out[True], out[False]
    check("honest.digests_pays_and_folds_nothing_recorded", on["ok"], on)
    check("honest.digests_body_reached_every_checker_place", on["took"] == on["places"], on)
    check("honest.digests_about_one_pull_a_place_a_body", 0 < on["pulls"] <= 1.5 * on["places"] * on["bodies"] and
          on["digest_bytes"] > 0, on)

    for dig in (True, False):
        P, lab, a, b = setup(dig, 49)
        c = a.pay([{"payee": b.account, "amount": 1_000_000}])
        old, bd = c.spent_head(), c.digest()
        pl = signer_places(P, lab.roster, old)
        asked = next(s for s in pl[:-1] if s in c.sigs)
        later = lab.net.checkers[pl[-1]]
        same = lab.net.checkers[asked].query(old["account"], old["index"], later._skip_ask(old, None, bd)(asked))
        other = lab.net.checkers[asked].query(old["account"], old["index"],
                                              later._skip_ask(old, None, b"\x05" * 32)(asked))
        out["q", dig] = {"same_blob": len(same[3]) if same else None, "other_blob": len(other[3]) if other else None,
                         "same_digest": bool(same) and same[0] == bd}
    q1, q0 = out["q", True], out["q", False]
    check("query.digests_same_body_answered_without_the_body", q1["same_digest"] and q1["same_blob"] == 0 and
          q1["other_blob"] > 0, q1)
    check("query.off_answers_carry_the_body", q0["same_digest"] and q0["same_blob"] > 0, q0)
    check("off.whole_bodies_no_pull", off["ok"] and off["took"] == off["places"] and off["pulls"] == 0 and
          off["digest_bytes"] == 0, off)
    fails = [r for r in RES if not r["pass"]]
    print(f"\n{len(RES) - len(fails)} of {len(RES)} passed, {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "counts": {"on": on, "off": off, "query_on": out["q", True], "query_off": out["q", False]}, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, 2-core lab, beside the suite"}, open(OUT, "w"), indent=1)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
