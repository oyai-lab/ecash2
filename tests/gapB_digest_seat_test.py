import json
import os
import pickle
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import Lab, Params, seed_preset, head_digest, body_digest

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "digest_seat_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

class Proxy:

    METHODS = ("echo_pull",)

    def __init__(self, c):
        self._c, self.seat, self.calls = c, c.seat, 0

    def echo_pull(self, hd, bd):
        self.calls += 1
        r = self._c.echo_pull(hd, bd)
        return pickle.loads(pickle.dumps(r))

def main():
    P = Params(**seed_preset("intro126"))
    check("intro126.pass_digests_on", P.pass_digests is True)
    lab = Lab(P, seats=300, seed=5, stake=22_000_000)
    b, c = lab.open_account("bob", 50_000_000), lab.open_account("carol", 0)
    x = b.pay([{"payee": c.account, "amount": 1_000}])
    check("pay.as_built", x is not None)
    held = [(s, v) for ch in lab.net.checkers.values() for d in ch.__dict__.get("echo_dig", {}).values()
            for v in d.values() for s in [ch.seat]]
    check("held.values_are_seats", held and all(not hasattr(v, "echo_pull") and v in lab.net.checkers for _, v in held),
          len(held))
    dig = {ch.seat: ch.__dict__.get("echo_dig", {}) for ch in lab.net.checkers.values()}
    try:
        pickle.dumps(dig)
        ok = True
    except Exception as e:
        ok = repr(e)
    check("held.crosses_a_process", ok is True, ok)

    a, s = [lab.net.checkers[k] for k in sorted(lab.net.checkers)[:2]]
    hd, bd, body = b"h" * 32, b"d" * 32, b"the body"
    s.__dict__.setdefault("echo_lazy", {}).setdefault(hd, {})[bd] = body
    a.echo_digest_in(hd, bd, s)
    check("digest_in.stores_seat", a.__dict__["echo_dig"][hd][bd] == s.seat)
    prox = {k: Proxy(v) for k, v in lab.net.checkers.items()}
    real = lab.net.checkers
    lab.net.checkers = prox
    try:
        snd = lab.net.checkers.get(a.__dict__["echo_dig"][hd][bd])
        got = snd.echo_pull(hd, bd)
    finally:
        lab.net.checkers = real
    check("pull.by_seat_through_net", got == body and prox[s.seat].calls == 1, (got, prox[s.seat].calls))

    a.echo_digest_in(hd, b"e" * 32, s)
    check("digest_in.object_sender_kept_as_seat", a.__dict__["echo_dig"][hd][b"e" * 32] == s.seat)

    y = c.pay([], [{"kind": "credit", "cert_obj": x, "out": 0}])
    check("fold.as_built", y is not None)
    n_ok = sum(r["pass"] for r in RES)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"checks": RES, "pass": n_ok, "of": len(RES), "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, 2-core cloud container"}, open(OUT, "w"), indent=1)
    print(f"{n_ok} of {len(RES)} PASS in {time.time() - T0:.1f} s")
    sys.exit(0 if n_ok == len(RES) else 1)

if __name__ == "__main__":
    main()
