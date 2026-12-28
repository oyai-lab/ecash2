import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ecash2.core import Lab, Params, seed_preset, signer_places, body_digest, ser, head_digest
import seed_echo_overlap_test as O
from nacl.signing import SigningKey

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed", "seed_echo_release_test.json")
W = O.W
check, refuses, RES = O.check, O.refuses, O.RES

def R(rel=True, jury=None, **more):
    kw = dict(echo_wait=True, echo_release=rel, echo_w=W, **more)
    return Params(**(seed_preset("c32", signers=jury, **kw) if jury else seed_preset("c32", **kw)))

def t_params():
    P = Params(**seed_preset("c32"))
    check("params.off_by_default", P.echo_release is False and P.echo_wait is False)
    try:
        Params(**seed_preset("c32", echo_release=True))
        check("params.needs_echo_wait", False, "accepted without echo_wait")
    except ValueError as e:
        check("params.needs_echo_wait", True, e)

def held_then_sign(P, seed, make_y, take=True):
    lab, a, b, c, x, y = O.slot(P, seed, 160)
    ch = lab.net.checkers[signer_places(P, lab.roster, a.head)[:P.m][-1]]
    y = make_y(a, x, y)
    if take:
        ch.echo_take(head_digest(a.head), body_digest(y.body), ser(y))
    return refuses(lambda: ch.sign(x))

def t_release():
    def rel(a, x, y):
        x.releases = [{"body": y.body}]
        return y
    for arm, P in (("as_built", R(False)), ("on", R(True))):
        lab, a, b, c, x, y = O.slot(P, 41, 160)
        ch = lab.net.checkers[signer_places(P, lab.roster, a.head)[:P.m][-1]]
        ch.echo_take(head_digest(a.head), body_digest(y.body), ser(y))
        rel(a, x, y)
        why = refuses(lambda: ch.sign(x))
        if arm == "as_built":
            check("release.as_built_echo_wait_refuses_it", why is not None and "rule E" in why,
                  f"{why} (as found)")
        else:
            check("release.echo_release_signs_it", why is None or "rule E" not in why, why)

def t_control():
    why = held_then_sign(R(True), 42, lambda a, x, y: y)
    check("control.owner_signed_other_body_still_refused", why is not None and "rule E" in why, why)

def t_forged():
    def stranger(a, x, y):
        k = SigningKey.generate()
        from ecash2.core import owner_msg
        y.owner = {"vk": k.verify_key.encode().hex(), "sig": k.sign(owner_msg(body_digest(y.body))).signature.hex()}
        return y
    why = held_then_sign(R(True), 43, stranger)
    check("forged.stranger_signed_body_stops_nothing", why is None, why)

def t_split(jury, seats, seed):
    tag = jury or "c32"
    P0 = R(True, jury=jury)
    _, _, _, _, got, why, dt = O.split(P0, seed, seats, True)
    check(f"split.{tag}.both_at_once_neither", got["x"] < P0.n and got["y"] < P0.n,
          f"m {P0.m}, n {P0.n}: x {got['x']}, y {got['y']}; {dt:.1f} s")
    _, _, _, _, got, why, dt = O.split(P0, seed + 100, seats, False)
    check(f"split.{tag}.x_first_only_x", got["x"] >= P0.n and got["y"] < P0.n,
          f"x {got['x']}, y {got['y']}; {dt:.1f} s")

def t_convict():
    P = R(True, payer_convict=True, head_convict=True)
    lab, a, x, y, got, why, _ = O.split(P, 44, 160, True)
    check("convict.meeting_turns_payer_in", a.head["account"] in lab.roster.convicted, why)

def t_honest():
    P = R(True)
    lab = Lab(P, seats=160, seed=45)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    t0 = time.time()
    for _ in range(3):
        a.pay(O.out(b))
        lab.roster.slot_wait(a.head["round"] + 1)
    check("honest.three_payments_pass", a.head["index"] == 4, f"index {a.head['index']}; {time.time() - t0:.2f} s")

def main():
    T0 = time.time()
    tests = [t_params, t_release, t_control, t_forged, lambda: t_split(None, 160, 46),
             lambda: t_split("v3933", 320, 47), t_convict, t_honest]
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
