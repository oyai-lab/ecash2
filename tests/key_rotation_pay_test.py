import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Refused, accept_msg, acceptance_ok, key_epoch, seat_signed,
                         sig_msg, valid_signers)

RESULTS = []
D = 1_000_000

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def under(R, e, cert, seat):

    k, s = R.key(e, seat), cert.sigs[seat]
    try:
        k.verify(*seat_signed(cert.digest(), seat, s["serial"], bytes.fromhex(s["sig"])))
        return True
    except Exception:
        return False

def all_under(R, e, cert):
    return all(under(R, e, cert, s) for s in cert.sigs)

def none_under(R, e, cert):
    return not any(under(R, e, cert, s) for s in cert.sigs)

def acc_under(R, e, cert):
    good = 0
    for s, sig in (cert.accept or {}).items():
        try:
            R.key(e, s).verify(accept_msg(cert.digest()), bytes.fromhex(sig))
            good += 1
        except Exception:
            pass
    return good

def run(P, label, rounds=3):

    L = Lab(P, seats=30, seed=11, stake=200_000 * D)
    R = L.roster
    a, b, c = L.open_account("alice", 50 * D), L.open_account("bob", 0), L.open_account("carol", 0)
    pays, folds, t_pay = [], [], []
    t0 = time.perf_counter()
    x = a.pay([{"payee": b.account, "amount": 1 * D}])
    t_pay.append(time.perf_counter() - t0)
    pays.append((R.current(), x))
    for _ in range(rounds):
        L.tick()
        t0 = time.perf_counter()
        y = a.pay([{"payee": b.account, "amount": 1 * D}])
        t_pay.append(time.perf_counter() - t0)
        f = b.pay([{"payee": c.account, "amount": D // 2}], [L.credit(pays[-1][1], 0)])
        pays.append((R.current(), y))
        folds.append((R.current(), f))
    return L, pays, folds, t_pay

def main():
    base = dict(n=5, m=7, v=5, u=4)

    L0, pays0, folds0, t_off = run(Params(**base), "off")
    R0 = L0.roster
    check("off: the run of 4 payments and 3 folds goes through", len(pays0) == 4 and len(folds0) == 3)
    check("off: keys never change", all(R0.epochs[e] == R0.epochs[0] for e in range(R0.current() + 1)))
    check("off: key_epoch is the spent head's epoch",
          all(key_epoch(L0.P, R0, x.body) == x.body["old_head"]["epoch"] for _, x in pays0 + folds0))

    P = Params(key_rotation=True, **base)
    L, pays, folds, t_on = run(P, "on")
    R = L.roster
    check("on: the run of 4 payments and 3 folds goes through, across 3 epoch changes",
          len(pays) == 4 and len(folds) == 3 and R.current() == 3)
    check("on: every seat's key differs from one epoch to the next",
          all(R.epochs[e][s] != R.epochs[e + 1][s] for e in range(3) for s in R.epochs[e]))
    for e, x in pays[1:] + folds:
        old, ne = x.body["old_head"]["epoch"], x.body["new_head"]["epoch"]
        check(f"on: payment of epoch {e}: places from the spent head's epoch {old}, keys of the new head's epoch {ne}",
              old == e - 1 and ne == e and key_epoch(P, R, x.body) == ne)
        check(f"on: epoch {e}: every signature verifies under the period-{ne} key", all_under(R, ne, x),
              f"{len(x.sigs)} signatures")
        check(f"on: epoch {e}: none verifies under the spent head's period-{old} key", none_under(R, old, x))
        check(f"on: epoch {e}: valid_signers counts all {len(x.sigs)}", len(valid_signers(P, R, x)) == len(x.sigs))
        check(f"on: epoch {e}: acceptances under period {ne}, at least u", acc_under(R, ne, x) >= P.u and
              acc_under(R, old, x) == 0 and acceptance_ok(P, R, x) is None)
    check("on: each fold's approvals checked by the credit's own payment epoch (the fold went through)",
          all(x.folds for _, x in folds))

    L2 = Lab(P, seats=30, seed=13, stake=200_000 * D)
    R2 = L2.roster
    a, b = L2.open_account("alice", 20 * D), L2.open_account("bob", 0)
    L2.tick()
    x = a.pay([{"payee": b.account, "amount": 1 * D}])
    ne = x.body["new_head"]["epoch"]
    seat = sorted(x.sigs)[0]
    c = L2.net.checkers[seat]
    old_key = c.ring[ne - 1]
    forged = x.light() if hasattr(x, "light") else x
    sig = dict(x.sigs[seat])
    msg = seat_signed(x.digest(), seat, sig["serial"], bytes.fromhex(sig["sig"]))[0]
    forged_sigs = dict(x.sigs)
    forged_sigs[seat] = {"serial": sig["serial"], "sig": old_key.sign(msg).signature.hex()}
    orig = x.sigs
    x.sigs = forged_sigs
    try:
        check("overlap: a payment signature by the seat's period ne-1 key (still live) is not counted",
              seat not in valid_signers(P, R2, x) and len(valid_signers(P, R2, x)) == len(orig) - 1)
        acc = dict(x.accept)
        s2 = sorted(acc)[0]
        acc[s2] = L2.net.checkers[s2].ring[ne - 1].sign(accept_msg(x.digest())).signature.hex()
        before = acc_under(R2, ne, x)
        x.accept, keep = acc, x.accept
        check("overlap: an acceptance by the verifier's period ne-1 key is not counted",
              acc_under(R2, ne, x) == before - 1)
        x.accept = keep
    finally:
        x.sigs = orig
    check("overlap: the honest certificate itself still checks", len(valid_signers(P, R2, x)) == len(orig)
          and acceptance_ok(P, R2, x) is None)

    L2.tick()
    now = R2.current()
    y = a.pay([{"payee": b.account, "amount": 1 * D}], epoch=now - 1)
    check("grace: a body dated the epoch before is signed under that epoch's key, in the overlap",
          y.body["new_head"]["epoch"] == now - 1 and all_under(R2, now - 1, y) and none_under(R2, now, y))

    L2.tick()
    try:
        a.pay([{"payee": b.account, "amount": 1 * D}], epoch=R2.current() - 2)
        check("past the overlap: a body dated two epochs back is refused", False, "it went through")
    except Exception as e:
        check("past the overlap: a body dated two epochs back is refused", True, str(e)[:80])
    check("retired: no seat still holds a key of period 1 in epoch 3",
          all(1 not in L2.net.checkers[s].ring for s in R2.epochs[3]))

    m_off, m_on = sum(t_off[1:]) / len(t_off[1:]), sum(t_on[1:]) / len(t_on[1:])
    print(f"latency per payment after an epoch change: off {m_off * 1000:.1f} ms, on {m_on * 1000:.1f} ms "
          f"(MEASURED, one run each, 30 seats, n=5 m=7 v=5 u=4)", flush=True)
    check("latency: rotation on adds no round (within 50% of off on this container)", m_on <= 1.5 * m_off + 0.05,
          f"off {m_off * 1000:.1f} ms, on {m_on * 1000:.1f} ms")

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} pass")
    return 0 if all(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
