import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, Refused, Silent, H, seed_preset, consortium_check, wire_msg, acceptance_ok
from ecash2 import wirejury as WJ

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "wire_canon_test.json")
CAP = 10_000_000_000
TIMES = {}

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def PW(preset="j128", **more):
    kw = dict(wire_jury=256, wire_cap=CAP, wire_canon=True)
    kw.update(more)
    return Params(**seed_preset(preset, **kw))

def raw(lab, payee, amount, at=None, n=[0]):
    n[0] += 1
    w = {"rail": "ACH", "ext_id": f"C-{n[0]:06d}", "amount": amount, "payee": payee, "epoch": lab.roster.current()}
    if at is not None:
        w["at"] = dict(at)
    return w

def sigs(lab, w, seats):
    return {s: lab.net.checkers[s].sk.sign(wire_msg(w)).signature.hex() for s in seats}

def expect_refused(name, fn):
    try:
        fn()
        check(name, False, "accepted")
    except Refused as e:
        check(name, True, e)

def t_params():
    P = Params()
    check("params.off_by_default", P.wire_canon is False)
    try:
        Params(wire_canon=True)
        check("params.needs_wire_jury", False, "accepted")
    except ValueError as e:
        check("params.needs_wire_jury", True, e)

def t_off_and_opening():
    lab = Lab(Params(**seed_preset("j128", wire_jury=256, wire_cap=CAP)), seats=400, seed=3)
    a = lab.open_account("a", 5_000_000)
    w = lab.wire(a.account, 1_000)["wire"]
    r = lab.roster.rand(w["epoch"]) if hasattr(lab.roster, "rand") else b""
    want = lab.roster.draw("wire-jury", H("wire-jury", w["rail"], w["ext_id"], r), w["epoch"], 256)
    check("off.no_head_bank_id_draw", "at" not in w and WJ.jury(lab.roster, w) == want)
    lab2 = Lab(PW(), seats=400, seed=3)
    b = lab2.open_account("b", 5_000_000)
    op = lab2.roster.account_beacon.get(b.account) is not None
    w0 = raw(lab2, "fresh-account", 1_000)
    r0 = lab2.roster.rand(w0["epoch"]) if hasattr(lab2.roster, "rand") else b""
    want0 = lab2.roster.draw("wire-jury", H("wire-jury", w0["rail"], w0["ext_id"], r0), w0["epoch"], 256)
    check("opening.no_head_keeps_bank_id_draw", op and WJ.jury(lab2.roster, w0) == want0)

def t_canon():
    P = PW()
    lab = Lab(P, seats=400, seed=11)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    ha = dict(a.head)
    t = time.perf_counter()
    w = lab.wire(a.account, 1_000)
    TIMES.setdefault("wire_on", []).append(time.perf_counter() - t)
    at = w["wire"].get("at")
    js = WJ.jury(lab.roster, w["wire"])
    want = lab.roster.draw("wire-canon", H("wire-canon", ha["account"], ha["index"], ha["beacon"]), ha["epoch"], 256)
    check("canon.names_head", at == {k: ha[k] for k in WJ.HEAD_REF}, at)
    check("canon.jury_from_seed_and_number", js == want and len(js) == 256)
    check("canon.admitted_171_of_256", len(w["quorum"]) >= 171 and set(w["quorum"]) <= set(js) and
          consortium_check(lab.roster, w["wire"], w["quorum"]) is None, f"{len(w['quorum'])} signatures")
    try:
        c = a.pay([{"payee": b.account, "amount": 400_000}], [w])
        ok = acceptance_ok(P, lab.roster, c) is None
    except Exception as e:
        ok, c = False, e
    check("canon.payee_folds_wire_and_pays", ok, "" if ok else c)

    w2 = raw(lab, a.account, 1_000, at=w["wire"]["at"])
    for _ in range(3):
        lab.tick()
    w3 = raw(lab, a.account, 1_000, at=w["wire"]["at"])
    check("nogrind.bank_id_and_epoch_not_inputs", WJ.jury(lab.roster, w2) == js and WJ.jury(lab.roster, w3) == js,
          f"wire epochs {w2['epoch']}, {w3['epoch']}; head epoch {ha['epoch']}")
    ws = lab.wires(a.account, 2 * CAP + 1_000)
    check("nogrind.split_wires_share_the_head_jury",
          len({frozenset(WJ.jury(lab.roster, x["wire"])) for x in ws}) == 1 and
          all(consortium_check(lab.roster, x["wire"], x["quorum"]) is None for x in ws), f"{len(ws)} wires")

    w4 = lab.wire(a.account, 1_000)["wire"]
    hn = a.head
    check("nextjury.next_head_number", w4["at"]["index"] == hn["index"] and hn["index"] > ha["index"] and
          WJ.jury(lab.roster, w4) == lab.roster.draw("wire-canon", H("wire-canon", hn["account"], hn["index"],
                                                                     hn["beacon"]), hn["epoch"], 256) and
          set(WJ.jury(lab.roster, w4)) != set(js), f"index {ha['index']} -> {hn['index']}")

    bare = raw(lab, a.account, 1_000)
    jb = WJ.jury(lab.roster, bare)
    hon_b = next(lab.net.checkers[s] for s in jb if lab.net.checkers[s].behavior == "honest")
    expect_refused("refuse.opened_account_without_head", lambda: WJ.sign_record(hon_b, bare))
    fake = raw(lab, a.account, 1_000, at={**{k: hn[k] for k in WJ.HEAD_REF}, "beacon": "00" * 32})
    hon_f = next(lab.net.checkers[s] for s in WJ.jury(lab.roster, fake)
                 if lab.net.checkers[s].behavior == "honest")
    expect_refused("refuse.other_seed", lambda: WJ.sign_record(hon_f, fake))
    other = raw(lab, b.account, 1_000, at={k: hn[k] for k in WJ.HEAD_REF})
    check("refuse.head_of_another_account", "not the payee" in (consortium_check(lab.roster, other, {}) or ""))
    late = raw(lab, a.account, 1_000, at={**{k: hn[k] for k in WJ.HEAD_REF}, "epoch": lab.roster.current() + 1})
    check("refuse.head_epoch_after_wire", "out of range" in (consortium_check(lab.roster, late, {}) or ""))

def t_parent():
    P = PW()
    lab = Lab(P, seats=400, seed=13)
    a = lab.open_account("a", 5_000_000)
    ha = dict(a.head)
    old = set(lab.roster.epochs[ha["epoch"]])
    try:
        lab.eject([])
        lab.tick()
    except Exception:
        lab.tick()
    w = raw(lab, a.account, 1_000, at={k: ha[k] for k in WJ.HEAD_REF})
    js = WJ.jury(lab.roster, w)
    check("parent.drawn_from_head_epoch_seats", set(js) <= old and w["epoch"] > ha["epoch"],
          f"head epoch {ha['epoch']}, wire epoch {w['epoch']}")

def t_third():
    lab = Lab(PW(), seats=400, seed=5, rotten=1 / 3)
    rot = [c.seat for c in lab.checkers if c.behavior == "rotten"]
    a = lab.open_account("a", 5_000_000)
    worst = 0
    for i in range(20):
        at = {k: a.head[k] for k in WJ.HEAD_REF}
        at["index"] = a.head["index"] + i
        w = raw(lab, a.account, 1_000, at=at)
        j = set(WJ.jury(lab.roster, w))
        worst = max(worst, len(j & set(rot)))
        if consortium_check(lab.roster, w, sigs(lab, w, rot)) is None:
            check("third.forged_wire_refused", False, f"admitted at head {at['index']}")
            return
    check("third.forged_wire_refused", True, f"20 head numbers; most rotten seats on one jury {worst} of 256")

def t_intro126():
    P = Params(**seed_preset("intro126", wire_jury=256, wire_cap=CAP, wire_canon=True))
    lab = Lab(P, seats=400, seed=17)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    w = lab.wire(a.account, 1_000)
    ok = "at" in w["wire"] and consortium_check(lab.roster, w["wire"], w["quorum"]) is None
    try:
        c = a.pay([{"payee": b.account, "amount": 400_000}], [w])
        ok = ok and acceptance_ok(P, lab.roster, c) is None
    except Exception as e:
        ok = False
        print(e)
    check("intro126.canon_wire_admitted_and_folded", ok)

def t_tier():

    from ecash2.core import stake_share
    from ecash2.pools import Level, TierPools
    P = Params(**seed_preset("intro122", signers="v3933", tier_pools=True, wire_jury=256, wire_tier="high",
                             wire_canon=True, call_timeout=60.0))
    lab = Lab(P, seats=640, seed=7)
    r = lab.roster
    for c in lab.checkers[:340]:
        r.stake[c.seat] = 22_000_000
    for c in lab.checkers[340:]:
        r.stake[c.seat] = 40_000_000
    r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                P.fixes["sign_key_unique"])
    k = stake_share(P)
    tp = TierPools(P, [Level("low", 20_000_000, int(20_000_000 / k)),
                       Level("high", 40_000_000, int(40_000_000 / k))]).attach(r)
    try:
        a = lab.open_account("a", 50_000_000)
        ha = dict(a.head)
        w = lab.wire(a.account, 1_000)
        js = WJ.jury(r, w["wire"])
        pools = tp.layout(r, ha["epoch"])["pools"]["high"]
        seed = H("wire-canon", ha["account"], ha["index"], ha["beacon"])
        pool = pools[int.from_bytes(H("tier-pool-pick", seed)[:8], "big") % len(pools)]
        ok = (w["wire"].get("at", {}).get("index") == ha["index"] and set(js) <= set(pool) and len(js) == 256 and
              consortium_check(r, w["wire"], w["quorum"]) is None)
        det = f"pool of {len(pool)} seats, {len(w['quorum'])} signatures"
    except Exception as x:
        ok, det = False, repr(x)
    check("tier.canon_draw_inside_the_head_seeds_pool", ok, det)

def t_latency(n=12):

    labs = {}
    for arm, on in (("off", False), ("on", True)):
        P = Params(**seed_preset("j128", wire_jury=256, wire_cap=CAP, wire_canon=on))
        lab = Lab(P, seats=400, seed=19)
        labs[arm] = (P, lab, lab.open_account("a", 50_000_000), lab.open_account("b", 0))
    wt = {"off": [], "on": []}
    pt = {"off": [], "on": []}
    for i in range(n + 2):
        for arm in (("off", "on") if i % 2 == 0 else ("on", "off")):
            P, lab, a, b = labs[arm]
            t = time.perf_counter()
            w = lab.wire(a.account, 1_000)
            assert consortium_check(lab.roster, w["wire"], w["quorum"]) is None
            dw = time.perf_counter() - t
            t = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1_000}], [w])
            assert acceptance_ok(P, lab.roster, c) is None
            dp = time.perf_counter() - t
            if i >= 2:
                wt[arm].append(dw)
                pt[arm].append(dp)
    out = {arm: {"wire_median_s": statistics.median(wt[arm]), "pay_fold_median_s": statistics.median(pt[arm]),
                 "pay_fold_p90_s": sorted(pt[arm])[int(0.9 * (len(pt[arm]) - 1))]} for arm in wt}
    r_w = out["on"]["wire_median_s"] / out["off"]["wire_median_s"]
    r_p = out["on"]["pay_fold_median_s"] / out["off"]["pay_fold_median_s"]
    out["ratio_wire"], out["ratio_pay_fold"], out["n_an_arm"] = r_w, r_p, n
    TIMES["latency"] = out
    check("latency.measured", True, f"wire {r_w:.3f}, pay with fold {r_p:.3f} of off ({n} an arm, interleaved, "
          f"MEASURED)")

for f in (t_params, t_off_and_opening, t_canon, t_parent, t_third, t_intro126, t_tier, t_latency):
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
    json.dump({"test": "wire_canon_test", "pass": n_ok, "of": len(RES), "checks": RES,
               "times": {k: v for k, v in TIMES.items() if k == "latency"},
               "basis": "MEASURED, 2-core lab, one process, 400 seats", "internal": True}, fh, indent=1)
sys.exit(0 if n_ok == len(RES) else 1)
