import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2 import core, opening as op, optin as oi
from ecash2.core import Lab, Params

OUT, MEAS, T0 = [], {}, time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)

def sk64(sk):
    return bytes(sk) + bytes(sk.verify_key)

def main():
    P = Params(n=5, m=7, v=5, u=4, hidden_amounts=True, profile="coin")
    lab = Lab(P, seats=160, seed=11, stake=22_000_000)
    a = lab.open_account("alice", 5_000_000)
    b = lab.open_account("bob", 3_000_000)
    c = lab.open_account("carol", 0)
    hsk = [SigningKey.generate() for _ in range(3)]
    H = [op.Holder(i + 1, sk64(s)) for i, s in enumerate(hsk)]
    R, store = oi.Registry(), oi.RecordStore()

    p = oi.make_policy(a.account, [bytes(s.verify_key) for s in hsk], 2, from_index=a.head["index"] + 1)
    o = {"policy": p, "owner": oi.owner_sign(p, a.owner),
         "holders": [oi.holder_sign(p, i, hsk[i - 1]) for i in (1, 2)]}
    check("a stranger's wallet cannot opt alice in",
          R.accept(dict(o, owner=oi.owner_sign(p, b.owner)), a.head["index"]) == "not signed by the account's owner")
    check("alice opts in with her own owner key", R.accept(o, a.head["index"]) is None)
    oi.keep_on(a)

    c0 = a.pay([{"payee": c.account, "amount": 100_000}])
    check("the payment from the head she opted in at stays private (nothing sealed)",
          oi.after_payment(a, R, c0, store) is None)
    ta, tb, certs_a, certs_b = [], [], [], []
    for k in range(3):
        t0 = time.perf_counter()
        ca = a.pay([{"payee": c.account, "amount": 200_000 + k}, {"payee": b.account, "amount": 50_000}])
        ta.append(time.perf_counter() - t0)
        certs_a.append(ca)
        t0 = time.perf_counter()
        cb = b.pay([{"payee": c.account, "amount": 300_000 + k}, {"payee": a.account, "amount": 40_000}])
        tb.append(time.perf_counter() - t0)
        certs_b.append(cb)
    MEAS["pay_s_opted_in_mean"] = round(sum(ta) / len(ta), 3)
    MEAS["pay_s_private_mean"] = round(sum(tb) / len(tb), 3)
    check("an opted-in payment carries exactly the fields of a private one (nothing added on the path)",
          all(set(x.body) == set(y.body) and [set(q) for q in x.body["outputs"]] == [set(q) for q in y.body["outputs"]]
              for x, y in zip(certs_a, certs_b)))
    t0 = time.perf_counter()
    sealed = [oi.after_payment(a, R, ca, store) for ca in certs_a]
    MEAS["after_payment_ms_mean"] = round((time.perf_counter() - t0) * 1000 / len(certs_a), 2)
    check("alice's device seals each record after the payment, off the path", all(s is not None for s in sealed))
    check("bob's wallet keeps nothing (he did not opt in)", getattr(b, "keep_openings", None) is None)
    bodies = [x.body for x in [c0] + certs_a + certs_b]
    check("the holders' audit finds every record of alice's, and looks at no payment of bob's",
          oi.audit(R, bodies, store) == [])
    store.recs.pop(core.body_digest(certs_a[1].body).hex())
    miss = oi.audit(R, bodies, store)
    check("a record missing is named by the audit", len(miss) == 1 and miss[0][3] == "no record"
          and miss[0][0] == core.body_digest(certs_a[1].body).hex(), miss)

    log = op.Log()
    rq = SigningKey.generate()
    rec = store.get(core.body_digest(certs_a[0].body))["rec"]
    seq = log.request(core.body_digest(certs_a[0].body), bytes(rq.verify_key), b"order")["seq"]
    sh = [s for s, _ in (H[0].release(rec, log, seq), H[2].release(rec, log, seq))]
    ops = op.open_record(rec, sh, sk64(rq), certs_a[0].body["outputs"])
    check("a quorum opens the one record, and every opening matches the certified payment's commitment and tag",
          [x["v"] for x in ops] == [200_000, 50_000] and [x["acct"] for x in ops] == [c.account, b.account])
    rec2 = store.get(core.body_digest(certs_a[2].body))["rec"]
    check("the request opens no other record", H[1].release(rec2, log, seq)[0] is None)
    check("the payees still open their own outputs as before", c.mine(certs_a[0], 0) and b.mine(certs_a[0], 1))

    n_ok = sum(x["pass"] for x in OUT)
    print("MEASURED:", MEAS)
    print(f"{n_ok} of {len(OUT)} {'ALL PASS' if n_ok == len(OUT) else 'FAILURES'} in {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "optin_lab_test.json"), "w") as f:
        json.dump({"checks": OUT, "measured": MEAS, "pass": n_ok, "total": len(OUT)}, f, indent=1)
    return 0 if n_ok == len(OUT) else 1

if __name__ == "__main__":
    sys.exit(main())
