import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import core, sigbatch
from ecash2.core import (Lab, Params, Refused, Stall, acceptance_ok, cert_valid, deser, ser,
                         sig_msg, valid_signers)

from sigbatch_craft import TORS, B, add, chal, enc, mul, L
SMALL = dict(n=5, m=7, v=5, u=4)
N = [0, 0]

def ok(name, cond, d=""):
    N[0] += 1
    N[1] += bool(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" ({d})" if d != "" else ""), flush=True)

def lab(on, off=(), **k):
    P = Params(**SMALL, batch_signatures=on, **k)
    if off:
        P.off(*off)
    return Lab(P, seats=40, seed=11)

class Crafty:

    def __init__(self, a, tor=TORS[1]):
        self.a, self.t, self.n = a, tor, 7
        self.pk = enc(mul(B, a))
        self.verify_key = self

    def encode(self):
        return self.pk

    def sign(self, m):
        self.n += 1
        R = enc(add(mul(B, self.n), self.t))
        self.signature = R + ((self.n + chal(R, self.pk, m) * self.a) % L).to_bytes(32, "little")
        return self

def run(on):
    lb = lab(on)
    a, b = lb.open_account("alice", 5_000_000), lb.open_account("bob", 0)
    c1 = a.pay([{"payee": b.account, "amount": 1_000_000}])
    b.pay([], [lb.credit(c1, 0)])
    b.pay([{"payee": a.account, "amount": 400_000}])
    return lb, a, b, c1

labs = {on: run(on) for on in (False, True)}
for on, (lb, a, b, c1) in labs.items():
    w = "on" if on else "off"
    ok(f"switch {w}: pay, fold, pay back; balances", b.balance() < 600_001 and b.balance() > 590_000, b.balance())
    P, r = lb.P, lb.roster
    ok(f"switch {w}: certificate and acceptance hold", cert_valid(P, r, c1) is None and acceptance_ok(P, r, c1) is None)
    good = valid_signers(P, r, c1)
    s0 = good[0]
    for name, junk in (("zeros", "00" * 64), ("short", "00" * 63), ("not hex", "zz"), ("not text", 7), ("another seat's", c1.sigs[good[1]]["sig"])):
        x = deser(ser(c1))
        x.sigs[s0]["sig"] = junk
        ok(f"switch {w}: one signature replaced ({name}): that seat alone is not counted", valid_signers(P, r, x) == good[1:])
        x = deser(ser(c1))
        v0 = next(iter(x.accept))
        x.accept = {**{v: "00" * 64 for v in x.accept}, v0: junk if isinstance(junk, str) else "7"}
        why = acceptance_ok(P, r, x)
        ok(f"switch {w}: junk acceptances ({name}) count for nothing", why is not None and why.startswith("only 0"), why)
    x = deser(ser(c1))
    x.accept = dict(list(x.accept.items())[:P.u - 1])
    ok(f"switch {w}: one acceptance too few", acceptance_ok(P, r, x) is not None)
    try:
        b.pay([], [lb.credit(c1, 0)])
        ok(f"switch {w}: a credit folds once", False)
    except (Refused, Stall, core.DoubleSpendCaught):
        ok(f"switch {w}: a credit folds once", True)
    k = r.key(0, s0)
    ok(f"switch {w}: the seats' keys are of one kind", isinstance(k, sigbatch.Key) == on)

for on in (False, True):
    lb = lab(on)
    a, b = lb.open_account("alice", 5_000_000), lb.open_account("bob", 0)
    places = core.signer_places(lb.P, lb.roster, a.head)
    seat = places[0]
    ch = lb.net.checkers[seat]
    ch.sk = Crafty(123457)
    for e in range(len(lb.roster.epochs)):
        lb.roster.epochs[e][seat] = ch.sk.encode().hex()
    sg = ch._sig(b"\1" * 32, 1)
    try:
        core.seat_verify(lb.roster.key(0, seat), b"\1" * 32, seat, 1, sg)
        took = True
    except core.BadSignatureError:
        took = False
    ok(f"switch {'on' if on else 'off'}: a signature crafted with a small-order point is "
       f"{'taken' if on else 'refused'}, alone", took == on)
    ck = core.Checks()
    try:
        ck.add(seat, lb.roster.key(0, seat), sig_msg(b"\1" * 32, seat, 1), sg)
        took = ck.valid() == [seat]
    except core.BadSignatureError:
        took = False
    ok(f"switch {'on' if on else 'off'}: and in a list the answer is the same", took == on)

for fix in (False, True):
    lb = lab(True, () if fix else ("sign_key_sound",))
    small = enc(TORS[1])
    keys = {c.seat: c.vk for c in lb.checkers}
    keys["s00003"] = small
    keys["s00004"] = enc(add(mul(B, 99), TORS[3]))
    e = lb.roster.new_epoch(keys)
    held = lb.roster.key(e, "s00003")
    one = enc(mul(B, 5)) + (5).to_bytes(32, "little")
    both = held is not None and all(sigbatch.judge([(held.encode(), m, one)]) == [True] for m in (b"pay alice", b"pay bob"))
    if fix:
        ok("fix on: a seat with a small-order key, or one with a small-order part, gets no place",
           held is None and lb.roster.key(e, "s00004") is None and
           sum(x[2] == "signing key is not sound" for x in lb.roster.refused_keys) == 2 and len(lb.roster.epochs[e]) == 38)
    else:
        ok("fix off: one signature of that seat stands for two messages (the attack)", both)
print(f"{N[1]} of {N[0]} PASS")
sys.exit(N[0] != N[1])
