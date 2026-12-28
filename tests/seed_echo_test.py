import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset,
                         signer_places, head_digest, body_digest, ser, owner_msg)
from nacl.signing import SigningKey

RES, T0, M = [], time.time(), {}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_echo_test.json")
SEATS = 320
ROTTEN = 44

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def J(on=True, **more):
    return Params(**seed_preset("c64", signers="v3933", echo_wait=on, **more))

def out(p, amount=1_000_000):
    return [{"payee": p.account, "amount": amount}]

def t_params():
    check("params.off_by_default", Params().echo_wait is False and Params().echo_w == -1.0)
    bad = []
    for kw in (dict(echo_wait=True), dict(echo_wait=1, **seed_preset("c64")), dict(echo_w=-0.5, **seed_preset("c64"))):
        try:
            Params(**kw)
            bad.append(sorted(kw))
        except ValueError:
            pass
    check("params.needs_seed_table_and_w", not bad, bad)

def split(P, seed):

    lab = Lab(P, seats=SEATS, seed=seed)
    a, b, c = lab.open_account("a", 50_000_000), lab.open_account("b", 0), lab.open_account("c", 0)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    A = a.sign_owner(a.build(out(b), [], epoch=r.current()))
    B = a.sign_owner(a.build(out(c, 2_000_000), [], epoch=r.current()))
    sp = list(signer_places(P, r, A.body["old_head"]))
    rot = sp[:ROTTEN]
    lab.set_behavior(rot, "rotten")
    hon = sp[ROTTEN:]
    half = len(hon) // 2
    sends = [(s, A) for s in rot + hon[:half]] + [(s, B) for s in rot + hon[half:]]
    gate = threading.Barrier(len(hon), timeout=120)
    real = core.Checker._reserve_and_claim

    def held(self, *x, **k):
        if self.seat in hon:
            try:
                gate.wait()
            except threading.BrokenBarrierError:
                pass
        return real(self, *x, **k)
    core.Checker._reserve_and_claim = held
    got = {"A": 0, "B": 0}
    whys = []
    lock = threading.Lock()

    def go(s, req):
        try:
            lab.net.checkers[s].sign(req)
            with lock:
                got["A" if req is A else "B"] += 1
        except (Refused, Silent, Stall, DoubleSpendCaught) as e:
            with lock:
                whys.append(str(getattr(e, "why", e)))
    t = time.time()
    th = [threading.Thread(target=go, args=x) for x in sends]
    for x in th:
        x.start()
    for x in th:
        x.join()
    core.Checker._reserve_and_claim = real
    return lab, a, got, whys, time.time() - t, P.n

def t_split_off():
    lab, a, got, whys, secs, n = split(J(False), 21)
    check("split_off.both_bodies_reach_threshold", got["A"] >= n and got["B"] >= n,
          f"signatures A {got['A']}, B {got['B']} of {n} needed (U1 as built: a double spend at 44 rotten of 128)")

def t_split_on():
    lab, a, got, whys, secs, n = split(J(True), 21)
    M["split_on_s"] = round(secs, 2)
    check("split_on.neither_body_reaches_threshold", got["A"] < n and got["B"] < n and
          sum("rule E" in w for w in whys) >= 84 - 2,
          f"signatures A {got['A']}, B {got['B']} of {n}; rule E refusals {sum('rule E' in w for w in whys)}; "
          f"{secs:.2f} s")
    lab, a, got, whys, secs, n = split(J(True, payer_convict=True, head_convict=True), 22)
    check("split_on.payer_turned_in", got["A"] < n and got["B"] < n and a.head["account"] in lab.roster.convicted,
          f"A {got['A']}, B {got['B']}; convicted {a.head['account'] in lab.roster.convicted}")

def t_forged():
    P = J(True)
    lab = Lab(P, seats=SEATS, seed=23)
    a, b, c = lab.open_account("a", 50_000_000), lab.open_account("b", 0), lab.open_account("c", 0)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    F = a.build(out(c, 2_000_000), [], epoch=r.current())
    k = SigningKey.generate()
    F.owner = {"vk": k.verify_key.encode().hex(), "sig": k.sign(owner_msg(body_digest(F.body))).signature.hex()}
    hd, fb = head_digest(F.body["old_head"]), ser(F)
    kept = sum(lab.net.checkers[s].echo_take(hd, body_digest(F.body), fb) for s in signer_places(P, r, a.head))
    why = None
    try:
        cert = a.pay(out(b))
    except (Refused, Silent, Stall) as e:
        why, cert = str(getattr(e, "why", e)), None
    check("forged.echo_blocks_nothing", kept == 0 and cert is not None, f"kept {kept}; {why}")

def t_honest():
    secs = {}
    for on in (False, True, False, True):
        P = J(on)
        lab = Lab(P, seats=SEATS, seed=24)
        a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
        a.pay(out(b))
        for _ in range(3):
            t = time.perf_counter()
            a.pay(out(b))
            secs.setdefault(on, []).append(time.perf_counter() - t)
        if on:
            sent = sum(getattr(c, "echo_sent", 0) for c in lab.net.checkers.values())
            ok = not getattr(lab.roster, "convicted", {}) and a.head["index"] == 5
    import statistics
    off, on_ = statistics.median(secs[False]), statistics.median(secs[True])
    M.update(pay_off_s=round(off, 3), pay_on_s=round(on_, 3), pay_change_pct=round(100 * (on_ / off - 1), 1),
             echo_messages_last_lab=sent)
    check("honest.certified_no_conviction", ok, f"payment median off {off:.2f} s, on {on_:.2f} s "
                                                f"({100 * (on_ / off - 1):+.0f} percent, MEASURED); echoes {sent}")

def main():
    for t in (t_params, t_split_off, t_split_on, t_forged, t_honest):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)", M)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "measured": M, "results": RES},
                  f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
