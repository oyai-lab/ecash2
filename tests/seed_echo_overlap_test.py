import json
import os
import random
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, Silent, Stall, DoubleSpendCaught, seed_preset,
                         signer_places, owner_msg, body_digest, deser, ser, head_digest)
from nacl.signing import SigningKey

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_echo_overlap_test.json")
if os.environ.get("ECASH2_PASS_DIGESTS") == "1":
    OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "echo_overlap_digests_test.json")
ECHO_K = int(os.environ.get("ECASH2_ECHO_CONCURRENT", "0"))
if ECHO_K:
    OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapA",
                       f"echo_overlap_concurrent{ECHO_K}_test.json")
    import ecash2.core as _core_e
    _net_init = _core_e.Net.__init__

    def _remote_net(self, _i=_net_init):
        _i(self)
        self.remote_calls = True
    _core_e.Net.__init__ = _remote_net
W = 0.3

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(fn):
    try:
        fn()
    except (Refused, Silent, Stall, DoubleSpendCaught) as e:
        return getattr(e, "why", str(e)) or type(e).__name__
    return None

def E(on=True, jury=None, **more):
    kw = dict(echo_wait=on, echo_overlap=on, echo_w=W, **more)
    if on and os.environ.get("ECASH2_PASS_DIGESTS") == "1":
        kw["pass_digests"] = True
    if on and ECHO_K:
        kw["echo_concurrent"] = ECHO_K
    return Params(**(seed_preset("c32", signers=jury, **kw) if jury else seed_preset("c32", **kw)))

def out(b, amount=1_000_000):
    return [{"payee": b.account, "amount": amount}]

def signed(a, cert):
    cert.owner = a.owner_sign(owner_msg(body_digest(cert.body)))
    return cert

def slot(P, seed, seats):
    lab = Lab(P, seats=seats, seed=seed)
    a, b, c = lab.open_account("a", 50_000_000), lab.open_account("b", 0), lab.open_account("c", 0)
    a.pay(out(b))
    r = lab.roster
    r.slot_wait(a.head["round"] + 1)
    x = signed(a, a.build(out(b), [], epoch=r.current()))
    y = signed(a, a.build(out(c, 2_000_000), [], epoch=r.current()))
    return lab, a, b, c, x, y

def split(P, seed, seats, together):

    lab, a, b, c, x, y = slot(P, seed, seats)
    r = lab.roster
    pl = signer_places(P, r, a.head)[:P.m]
    k = 2 * P.n - P.m
    bad = random.Random(seed).sample(pl, k)
    for s in bad:
        lab.net.checkers[s].behavior = "rotten"
    hon = [s for s in pl if s not in bad]
    early, late = hon[:len(hon) // 2], hon[len(hon) // 2:]
    got, why, lock = {"x": 0, "y": 0}, set(), threading.Lock()

    def go(tag, q, s):
        try:
            lab.net.checkers[s].sign(q)
            with lock:
                got[tag] += 1
        except (Refused, Silent) as e:
            with lock:
                why.add(str(getattr(e, "why", e))[:70])

    jobs = [("x", x, s) for s in bad + late] + [("y", y, s) for s in bad + early]
    t0 = time.time()
    if together:
        th = [threading.Thread(target=go, args=j) for j in jobs]
        for t in th:
            t.start()
        for t in th:
            t.join()
    else:
        for j in jobs:
            go(*j)
    return lab, a, x, y, got, sorted(why), time.time() - t0

def t_params():
    check("params.off_by_default", Params().echo_overlap is False)
    bad = []
    for kw in (dict(echo_overlap=True), dict(echo_overlap=True, **seed_preset("c32")),
               dict(echo_overlap=1, echo_wait=True, **seed_preset("c32"))):
        try:
            Params(**kw)
            bad.append(kw)
        except ValueError:
            pass
    check("params.needs_echo_wait", not bad, bad)

def t_split(jury, seats, seed):
    tag = "split" + ("" if jury is None else "_" + jury)
    P0 = E(False, jury)
    _, _, _, _, got, why, _ = split(P0, seed, seats, False)
    check(f"{tag}.off_both_bodies_reach_n", got["x"] >= P0.n and got["y"] >= P0.n,
          f"m {P0.m}, n {P0.n}: x {got['x']}, y {got['y']} (as found: the double spend rule E is for)")
    P1 = E(True, jury)
    _, _, _, _, got, why, dt = split(P1, seed, seats, True)
    check(f"{tag}.on_together_neither_reaches_n", got["x"] < P1.n and got["y"] < P1.n,
          f"x {got['x']}, y {got['y']}, overlap {2 * P1.n - P1.m}; {why}; {dt:.2f} s")
    _, _, _, _, got, why, dt = split(P1, seed, seats, False)
    check(f"{tag}.on_x_first_only_x", got["x"] >= P1.n and got["y"] < P1.n,
          f"x {got['x']}, y {got['y']}; {why}")

def t_convict():
    P = E(True, payer_convict=True, head_convict=True)
    lab, a, x, y, got, why, _ = split(P, 21, 160, True)
    acct = a.head["account"]
    check("convict.meeting_turns_payer_in", acct in lab.roster.convicted and got["x"] < P.n and got["y"] < P.n,
          f"convicted {acct in lab.roster.convicted}; {why}")

def lone(P, seed, seats, tamper):

    lab, a, b, c, x, y = slot(P, seed, seats)
    r = lab.roster
    pl = signer_places(P, r, a.head)[:P.m]
    key = head_digest(a.head)
    e = tamper(x, y, a, lab, b, c)
    s0 = pl[-1]
    lab.net.checkers[s0].echo_in(key, body_digest(e.body) if not getattr(e, "_bd", None) else e._bd, e)
    return refuses(lambda: lab.net.checkers[s0].sign(x)), lab, a, x

def t_forged():
    P = E(True)

    def stranger(x, y, a, lab, b, c):
        k = SigningKey.generate()
        y.owner = {"vk": k.verify_key.encode().hex(), "sig": k.sign(owner_msg(body_digest(y.body))).signature.hex()}
        return y
    why, *_ = lone(P, 31, 160, stranger)
    check("forged.stranger_signed_echo_stops_nothing", why is None, why)

    def altered(x, y, a, lab, b, c):
        z = deser(ser(y))
        z._bd = body_digest(y.body)
        z.body["outputs"][0]["amount"] += 1
        return z
    why, *_ = lone(P, 32, 160, altered)
    check("forged.altered_echo_stops_nothing", why is None, why)

    why, *_ = lone(P, 33, 160, lambda x, y, a, lab, b, c: y)
    check("forged.control_owner_signed_echo_refuses", why is not None and "rule E" in why, why)

def t_resign():
    P = E(True, seed_resign=True)

    def other_round(x, y, a, lab, b, c):
        z = deser(ser(x))
        z.body["new_head"]["round"] = x.body["new_head"]["round"] + 1
        z.owner = a.owner_sign(owner_msg(body_digest(z.body)))
        return z
    why, *_ = lone(P, 34, 160, other_round)
    check("resign.same_content_echo_stops_nothing", why is None, why)

def t_release():
    for arm, P in (("overlap", E(True)), ("as_built", Params(**seed_preset("c32", echo_wait=True, echo_w=W)))):
        lab, a, b, c, x, y = slot(P, 35, 160)
        pl = signer_places(P, lab.roster, a.head)[:P.m]
        y.releases = [{"body": x.body}]
        ch = lab.net.checkers[pl[-1]]
        if arm == "overlap":
            ch.echo_in(head_digest(a.head), body_digest(x.body), x)
        else:
            ch.echo_take(head_digest(a.head), body_digest(x.body), ser(x))
        why = refuses(lambda: ch.sign(y))
        if arm == "overlap":
            check("release.named_release_passes_the_echo", why is None or "rule E" not in why, why)
        else:
            check("release.as_built_echo_wait_refuses_it", why is not None and "rule E" in why,
                  f"{why} (as found: echo_wait alone counts only same content as one body)")

def t_silent_and_honest():
    P = E(True)
    lab = Lab(P, seats=160, seed=36)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    a.pay(out(b))
    lab.roster.slot_wait(a.head["round"] + 1)
    pl = signer_places(P, lab.roster, a.head)[:P.m]
    for s in pl[:2]:
        lab.net.checkers[s].behavior = "silent"
        lab.net.checkers[s].__dict__.pop("echo_lazy", None)
    t0 = time.time()
    for _ in range(3):
        lab.roster.slot_wait(a.head["round"] + 1)
        a.pay(out(b))
    heard = sum(len(lab.net.checkers[s].__dict__.get("echo_lazy", {})) for s in pl[2:])
    quiet = sum(len(lab.net.checkers[s].__dict__.get("echo_lazy", {})) for s in pl[:2])
    check("silent.two_silent_places_payments_pass", a.head["index"] == 5 and quiet == 0 and heard > 0,
        f"index {a.head['index']}; echoes held by the silent places {quiet}; "
        f"{time.time() - t0:.2f} s for three payments")

def main():
    tests = [t_params, lambda: t_split(None, 160, 12), lambda: t_split("v3933", 320, 13), t_convict, t_forged,
             t_resign, t_release, t_silent_and_honest]
    for t in tests:
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(getattr(t, "__name__", "t") + ".error", False, f"{type(e).__name__}: {e}")
    n = sum(x["pass"] for x in RES)
    print(f"{n} of {len(RES)} ({time.time() - T0:.1f} s)")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"pass": n, "of": len(RES), "seconds": round(time.time() - T0, 1), "results": RES}, f, indent=1)
    sys.exit(0 if n == len(RES) else 1)

if __name__ == "__main__":
    main()
