import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ecash2.core import (Lab, Params, seed_preset, valid_signers, signer_places, sig_epoch,
                         at_epoch, sig_msg, seat_verify, Certificate, accept_msg, acc_pair, acceptance_ok,
                         verifier_places, key_epoch)

RES, T0 = [], time.time()
OUT = os.path.join(HERE, "..", "results", "seed", "sign_epoch_test.json")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def params(**more):
    base = seed_preset("intro122")
    kw = {k: v for k, v in base.items() if k not in ("m", "n", "v", "u", "table_cap")}
    kw.update(more)
    return Params(**seed_preset("c32", **kw))

def with_sigs(cert, sigs):
    c = Certificate.__new__(Certificate)
    c.__dict__.update(cert.__dict__)
    c.sigs = sigs
    return c

def forged(lab, cert, es):

    bd, out, by = cert.digest(), {}, {c.seat: c for c in lab.checkers}
    for seat, s in cert.sigs.items():
        sk = by[seat]._sk(None)
        out[seat] = {"serial": s["serial"],
                     "sig": (sk.sign(at_epoch(sig_msg(bd, seat, s["serial"]), es)).signature + es.to_bytes(4, "big")).hex()}
    return out

def with_acc(cert, acc):
    c = Certificate.__new__(Certificate)
    c.__dict__.update(cert.__dict__)
    c.accept = dict(acc)
    return c

def approvers(P, lab, cert) -> list:

    r, out = lab.roster, []
    e = key_epoch(P, r, cert.body)
    for s in verifier_places(P, r, cert.spent_head()):
        try:
            r.key(e, s).verify(*acc_pair(P, r, cert.body, cert.digest(), cert.accept[s]))
            out.append(s)
        except Exception:
            pass
    return out

def forged_acc(lab, cert, es):

    by, bd, out = {c.seat: c for c in lab.checkers}, cert.digest(), dict(cert.accept)
    for s in verifier_places(lab.P, lab.roster, cert.spent_head()):
        if s in cert.accept:
            sk = by[s]._sk(None)
            out[s] = (sk.sign(accept_msg(bd)).signature if es is None else
                      sk.sign(at_epoch(accept_msg(bd), es)).signature + es.to_bytes(4, "big")).hex()
    return out

def epochs(lab, k):
    r, P = lab.roster, lab.P
    for _ in range(k):
        r.new_epoch({c.seat: c.vk for c in lab.checkers}, {c.seat: (c.bpk, c.bpop) for c in lab.checkers},
                    P.fixes["proof_of_possession"], P.fixes["tombstone"], P.fixes["bls_key_unique"],
                    P.fixes["sign_key_unique"])

def main():
    P0 = Params()
    check("default.params_off", P0.sign_epoch is False)
    check("default.intro122_off", Params(**seed_preset("intro122")).sign_epoch is False,
          "preset unchanged this run (OPEN: carry it once approvals name the epoch too)")

    Poff = params()
    lab0 = Lab(Poff, seats=Poff.m + Poff.v + 20, seed=21)
    a0, b0 = lab0.open_account("a", 50_000_000), lab0.open_account("b", 0)
    c0 = a0.pay([{"payee": b0.account, "amount": 1_000_000}])
    lens0 = sorted({len(bytes.fromhex(s["sig"])) for s in c0.sigs.values()})
    check("default.off_form_unchanged", set(lens0) <= {64, 76}, f"signature lengths {lens0}")
    alens0 = sorted({len(bytes.fromhex(c0.accept[s])) for s in verifier_places(Poff, lab0.roster, c0.spent_head())
                     if s in c0.accept})
    check("approvals.off_form_unchanged", alens0 == [64], f"approval lengths {alens0}")

    P = params(sign_epoch=True)
    lab = Lab(P, seats=P.m + P.v + 20, seed=21)
    r = lab.roster
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    epochs(lab, 2)
    t = time.time()
    c = a.pay([{"payee": b.account, "amount": 1_000_000}])
    pay_s = time.time() - t
    c2 = a.pay([{"payee": b.account, "amount": 1_000_000}])
    t = time.time()
    b.pay([], [lab.credit(c, 0), lab.credit(c2, 0)])
    fold_s = time.time() - t
    check("pays.fold_of_two_on", b.head["balance"] == 2_000_000 and a.head["index"] == 3,
          f"b balance {b.head['balance']}; fold {fold_s:.2f} s (MEASURED)")
    lens = sorted({len(bytes.fromhex(s["sig"])) for s in c.sigs.values()})
    eps = sorted({sig_epoch(s["sig"]) for s in c.sigs.values()})
    check("form.names_current_epoch", set(lens) <= {68, 80} and eps == [r.current()],
          f"lengths {lens}, epochs named {eps}, current {r.current()}")
    vs = valid_signers(P, r, c)
    check("pays.delivered_all_count", len(vs) >= P.n and len(vs) == len(c.sigs),
          f"{len(vs)} of {len(c.sigs)} signatures count, {P.n} needed; pay {pay_s:.2f} s (MEASURED)")

    vp = [x for x in verifier_places(P, r, c.spent_head()) if x in c.accept]
    alens = sorted({len(bytes.fromhex(c.accept[x])) for x in vp})
    aeps = sorted({int.from_bytes(bytes.fromhex(c.accept[x])[-4:], "big") for x in vp})
    check("approvals.form_names_current_epoch", alens == [68] and aeps == [r.current()],
          f"{len(vp)} approvals; lengths {alens}, epochs named {aeps}, current {r.current()}")
    na = len(approvers(P, lab, c))
    check("approvals.acceptance_holds_on", acceptance_ok(P, r, c) is None and na == len(vp) and na >= P.u,
          f"{na} of {len(vp)} count, {P.u} needed")
    old_a = with_acc(c, forged_acc(lab, c, None))
    na_on, na_off = len(approvers(P, lab, old_a)), len(approvers(Poff, lab, old_a))
    check("approvals.old_form_refused_on_counted_off", na_on == 0 and na_off == len(vp) and
          acceptance_ok(P, r, old_a) is not None, f"on {na_on}, off {na_off} of {len(vp)}; acceptance on: "
          f"{acceptance_ok(P, r, old_a)}")
    na_f = len(approvers(P, lab, with_acc(c, forged_acc(lab, c, r.current() + 1))))
    na_b = len(approvers(P, lab, with_acc(c, forged_acc(lab, c, c.body["new_head"]["epoch"] - 1))))
    na_n = len(approvers(P, lab, with_acc(c, forged_acc(lab, c, r.current()))))
    check("approvals.future_and_before_refused", na_f == 0 and na_b == 0 and na_n == len(vp),
          f"after now {na_f}, before new head {na_b}, control now {na_n} of {len(vp)}")
    bad_a = dict(c.accept); x0a = bytearray.fromhex(bad_a[vp[0]]); x0a[-1] ^= 1; bad_a[vp[0]] = bytes(x0a).hex()
    check("approvals.changed_epoch_byte_refused", len(approvers(P, lab, with_acc(c, bad_a))) == len(vp) - 1)

    by = {x.seat: x for x in lab.checkers}
    bd = c.digest()
    old = {s: {"serial": x["serial"], "sig": by[s]._sk(None).sign(sig_msg(bd, s, x["serial"])).signature.hex()}
           for s, x in c.sigs.items()}
    n_on, n_off = len(valid_signers(P, r, with_sigs(c, old))), len(valid_signers(Poff, r, with_sigs(c, old)))
    check("old.form_without_epoch_refused", n_on == 0 and n_off == len(old), f"on {n_on}, off {n_off} of {len(old)}")

    now = r.current()
    n_f = len(valid_signers(P, r, with_sigs(c, forged(lab, c, now + 1))))
    check("future.epoch_after_now_refused", n_f == 0, f"{n_f} count")
    ne = c.body["new_head"]["epoch"]
    n_b = len(valid_signers(P, r, with_sigs(c, forged(lab, c, ne - 1)))) if ne > 0 else 0
    check("before.epoch_before_new_head_refused", n_b == 0, f"{n_b} count (new head epoch {ne})")
    n_now = len(valid_signers(P, r, with_sigs(c, forged(lab, c, now))))
    check("before.control_current_counts", n_now == len(c.sigs), f"{n_now} of {len(c.sigs)}")

    epochs(lab, 1)
    n_g1 = len(valid_signers(P, r, with_sigs(c, forged(lab, c, ne + 1))))
    epochs(lab, 1)
    n_g2 = len(valid_signers(P, r, with_sigs(c, forged(lab, c, ne + 2))))
    n_g1b = len(valid_signers(P, r, with_sigs(c, forged(lab, c, ne + 1))))
    check("grace.one_epoch_later_counts", n_g1 == len(c.sigs) and n_g1b == len(c.sigs), f"{n_g1}, {n_g1b}")
    check("grace.two_epochs_later_refused", n_g2 == 0, f"{n_g2} count, epoch_grace {P.epoch_grace}")
    ga1 = len(approvers(P, lab, with_acc(c, forged_acc(lab, c, ne + 1))))
    ga2 = len(approvers(P, lab, with_acc(c, forged_acc(lab, c, ne + 2))))
    check("approvals.grace_one_counts_two_refused", ga1 == len(vp) and ga2 == 0, f"one later {ga1}, two later {ga2}")

    s0, x0 = next(iter(c.sigs.items()))
    try:
        seat_verify(r.key(ne if not P.key_rotation else ne, s0), bd, s0, x0["serial"], bytes.fromhex(x0["sig"]))
        ok = True
    except Exception as e:
        ok = repr(e)
    bad = bytearray.fromhex(x0["sig"]); bad[-1] ^= 1
    try:
        seat_verify(r.key(ne, s0), bd, s0, x0["serial"], bytes(bad))
        ok2 = False
    except Exception:
        ok2 = True
    check("evidence.new_form_verifies_and_epoch_is_bound", ok is True and ok2, f"{ok}, changed epoch refused {ok2}")

    import random
    from ecash2.core import H, at_epoch, epoch_window, in_window
    rng = random.Random(7)
    same = all(at_epoch(m, es) == H("at-epoch", m, es) for m, es in
               ((rng.randbytes(rng.choice([0, 1, 31, 32, 33, 200])), rng.choice([0, 1, 9, 10, 2 ** 31, rng.randrange(10 ** 6)]))
                for _ in range(2000)))
    check("speed.at_epoch_same_bytes", same, "2,000 random messages and epochs")

    class _R:
        def __init__(self, now, hard):
            self.epochs, self.hard_epochs = [None] * (now + 1), set(hard)

        def current(self):
            return len(self.epochs) - 1

    def old_rule(P, roster, ne, es):
        now = roster.current()
        if not ne <= es <= now:
            return False
        return es - ne <= P.epoch_grace + sum(1 for h in roster.hard_epochs if ne < h <= es)
    diff = 0
    for _ in range(20000):
        now = rng.randrange(0, 12)
        hard = {rng.randrange(0, 13) for _ in range(rng.randrange(0, 4))}
        ne, es = rng.randrange(-1, 13), rng.randrange(-1, 14)
        R2 = _R(now, hard)
        if in_window(P, epoch_window(P, R2, {"new_head": {"epoch": ne}}), es) != old_rule(P, R2, ne, es):
            diff += 1
    check("speed.window_rule_same", diff == 0, f"{diff} of 20,000 random cases differ")
    check("speed.window_malformed_body", epoch_window(P, r, {"new_head": {"epoch": "1"}}) is None and
          epoch_window(P, r, {}) is None and epoch_window(P, r, {"new_head": []}) is None)

    passed = sum(x["pass"] for x in RES)
    print(f"{passed} of {len(RES)} PASS in {time.time() - T0:.1f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"test": "sign_epoch_test", "passed": passed, "of": len(RES), "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, 2-core lab beside the attack pass", "checks": RES}, open(OUT, "w"), indent=1)
    sys.exit(0 if passed == len(RES) else 1)

if __name__ == "__main__":
    main()
