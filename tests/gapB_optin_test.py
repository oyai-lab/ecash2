import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2 import core, opening as op, optin as oi
from ecash2.core import Lab, Params, SEED_PRESETS

OUT, MEAS, T0 = [], {}, time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)

def sk64(sk):
    return bytes(sk) + bytes(sk.verify_key)

def signed_optin(w, hsk, t=2, rules=None):
    p = oi.make_policy(w.account, [bytes(s.verify_key) for s in hsk], t, from_index=w.head["index"] + 1, rules=rules)
    return {"policy": p, "owner": oi.owner_sign(p, w.owner),
            "holders": [oi.holder_sign(p, i, hsk[i - 1]) for i in range(1, t + 1)]}

def lab_of(on, hidden=True):
    P = Params(n=5, m=7, v=5, u=4, hidden_amounts=hidden, profile="coin" if hidden else Params().profile,
               lawful_optin=on)
    lab = Lab(P, seats=160, seed=11, stake=22_000_000)
    return lab, lab.open_account("alice", 5_000_000), lab.open_account("bob", 3_000_000), lab.open_account("carol", 0)

def main():
    I = SEED_PRESETS["intro126"]
    check("intro126 has lawful_optin on; Params() off", I.get("lawful_optin") is True and Params().lawful_optin is False)

    lab, a, b, c = lab_of(False)
    hsk = [SigningKey.generate() for _ in range(3)]
    check("off: Lab.opt_in refuses, no registry on the roster",
          lab.opt_in(a, signed_optin(a, hsk)) == "lawful_optin is off" and getattr(lab.roster, "optin", None) is None)
    a.pay([{"payee": c.account, "amount": 100_000}])
    off_body = a.pay([{"payee": c.account, "amount": 200_000}, {"payee": b.account, "amount": 50_000}]).body
    check("off: the wallet keeps nothing", getattr(a, "keep_openings", None) is None)

    lab, a, b, c = lab_of(True)
    hsk = [SigningKey.generate() for _ in range(3)]
    H = [op.Holder(i + 1, sk64(s)) for i, s in enumerate(hsk)]
    bad = signed_optin(a, hsk)
    bad = dict(bad, owner=oi.owner_sign(bad["policy"], b.owner))
    check("on: a stranger cannot opt alice in", lab.opt_in(a, bad) == "not signed by the account's owner")
    check("on: alice opts in with her own owner key", lab.opt_in(a, signed_optin(a, hsk)) is None)
    check("on: bob, who did not opt in, keeps nothing", getattr(b, "keep_openings", None) is None)
    c0 = a.pay([{"payee": c.account, "amount": 100_000}])
    check("on: the payment from the head she opted in at stays private (nothing sealed)",
          lab.optin_store.get(core.body_digest(c0.body)) is None)
    calls = []
    real = oi.after_payment
    oi.after_payment = lambda w, *x: (calls.append(w.account), real(w, *x))[1]
    certs_a, certs_b, ta, tb = [], [], [], []
    for k in range(3):
        t0 = time.perf_counter()
        certs_a.append(a.pay([{"payee": c.account, "amount": 200_000 + k}, {"payee": b.account, "amount": 50_000}]))
        ta.append(time.perf_counter() - t0)
        t0 = time.perf_counter()
        certs_b.append(b.pay([{"payee": c.account, "amount": 300_000 + k}, {"payee": a.account, "amount": 40_000}]))
        tb.append(time.perf_counter() - t0)
    oi.after_payment = real
    check("on: optin is called only for the owner who opted in, never on bob's payments",
          calls == [a.account] * 3, calls)
    MEAS["pay_s_opted_in_mean"] = round(sum(ta) / len(ta), 3)
    MEAS["pay_s_private_mean"] = round(sum(tb) / len(tb), 3)
    check("on: each later payment of alice's has its record sealed after the certificate, with no call by her",
          all(lab.optin_store.get(core.body_digest(x.body)) is not None for x in certs_a))
    check("on: no record for any payment of bob's",
          all(lab.optin_store.get(core.body_digest(x.body)) is None for x in certs_b))
    check("on: the wallet lets go of each opening once sealed", a.keep_openings == {})
    check("on: a payment body has the same fields with the switch on or off, opted in or not",
          set(certs_a[0].body) == set(off_body) == set(certs_b[0].body) and
          [set(q) for q in certs_a[0].body["outputs"]] == [set(q) for q in off_body["outputs"]])
    bodies = [x.body for x in [c0] + certs_a + certs_b]
    check("on: the holders' audit finds every record, and reads no payment of bob's",
          oi.audit(lab.optin_registry, bodies, lab.optin_store) == [])

    log, rq = op.Log(), SigningKey.generate()
    d0 = core.body_digest(certs_a[0].body)
    rec = lab.optin_store.get(d0)["rec"]
    seq = log.request(d0, bytes(rq.verify_key), b"order")["seq"]
    one = H[0].release(rec, log, seq)[0]
    try:
        op.open_record(rec, [one], sk64(rq), certs_a[0].body["outputs"])
        lone = False
    except op.OpenError:
        lone = True
    check("on: one key holder alone opens nothing", lone)
    sh = [one, H[2].release(rec, log, seq)[0]]
    ops = op.open_record(rec, sh, sk64(rq), certs_a[0].body["outputs"])
    check("on: a quorum of two opens the one record, and it matches the certified payment",
          [x["v"] for x in ops] == [200_000, 50_000] and [x["acct"] for x in ops] == [c.account, b.account])
    rec2 = lab.optin_store.get(core.body_digest(certs_a[2].body))["rec"]
    check("on: that request opens no other record", H[1].release(rec2, log, seq)[0] is None)
    check("on: the payees still open their own outputs", c.mine(certs_a[0], 0) and b.mine(certs_a[0], 1))

    lab, a, b, c = lab_of(True, hidden=False)
    hsk = [SigningKey.generate() for _ in range(3)]
    check("on, open amounts: the opt-in is taken", lab.opt_in(a, signed_optin(a, hsk)) is None)
    a.pay([{"payee": c.account, "amount": 100_000}])
    x = a.pay([{"payee": c.account, "amount": 200_000}])
    check("on, open amounts: payments go through; no record sealed (amount and payee already open)",
          lab.optin_store.get(core.body_digest(x.body)) is None and x.body["outputs"][0]["amount"] == 200_000)

    n_ok = sum(x["pass"] for x in OUT)
    print("MEASURED (2-core lab; a reading):", MEAS)
    print(f"{n_ok} of {len(OUT)} {'ALL PASS' if n_ok == len(OUT) else 'FAILURES'} in {time.time() - T0:.1f} s")
    d = os.path.join(R0, "results", "gapB")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "optin_test.json"), "w") as f:
        json.dump({"checks": OUT, "measured": MEAS, "pass": n_ok, "total": len(OUT)}, f, indent=1)
    return 0 if n_ok == len(OUT) else 1

if __name__ == "__main__":
    sys.exit(main())
