import dataclasses
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2.core import (Lab, Params, Proof, Refused, cert_valid, Stall, DoubleSpendCaught, ser, deser, false_proof_signers,
                         is_hidden, addressed_to)
from ecash2 import hidden

PROFILE = sys.argv[1] if len(sys.argv) > 1 else "coin"
COMPACT = os.environ.get("ECASH2_COMPACT") == "1"
SMALL = dict(n=5, m=7, v=5, u=4)
RESULTS = []

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def refused(name, fn, why=None):
    try:
        fn()
        check(name + " -> refused", False, "it went through")
    except (Refused, Stall, DoubleSpendCaught) as e:
        w = getattr(e, "why", str(e))
        check(name + " -> refused", why is None or why in w, w)

def main():
    t0 = time.time()
    P = Params(**SMALL, hidden_amounts=True, profile=PROFILE, pq_seal=os.environ.get("ECASH2_PQ_SEAL") == "1",
               pq_owner=os.environ.get("ECASH2_PQ_OWNER") == "1",
               batch_signatures=os.environ.get("ECASH2_BATCH_SIGS") == "1",
               signature_queue=4096 if os.environ.get("ECASH2_SIG_QUEUE") == "1" else 0,
               compact_proofs=COMPACT)

    stake = 22_000_000 if PROFILE == "coin" else 2_000_000_000

    lab = Lab(P, seats=160 if PROFILE == "coin" else 40, seed=11, stake=stake)
    prof = hidden.PROFILES[PROFILE]

    S = 20 if PROFILE == "banknote" else 1
    a = lab.open_account("alice", 5_000_000 * S)
    b = lab.open_account("bob", 0)
    c = lab.open_account("carol", 0)
    check("accounts open with hidden heads", all("balance_c" in w.head and "balance" not in w.head for w in (a, b, c)))
    check("alice holds what was wired, less the opening fee and the toll", a.balance() == 5_000_000 * S,
          str(a.balance()))
    check("opening: fee credit is the opening fee", a.fc_open.v == P.open_fee, str(a.fc_open.v))

    cert = a.pay([{"payee": b.account, "amount": 1_500_000 * S}, {"payee": c.account, "amount": 250_000 * S}])
    blob = ser(cert)

    plain = re.sub(rb"[0-9a-f]{64,}", b"#", blob)
    check("the readable part of the payment is what is searched", b'"fee":10' in plain and len(plain) < 4_000, str(len(plain)))
    check("the certified payment is hidden", is_hidden(cert.body))
    check("no amount and no payee account appears in what the checkers see",
          str(1_500_000 * S).encode() not in plain and str(250_000 * S).encode() not in plain and b.account.encode() not in blob and
          c.account.encode() not in blob)
    check("alice's new balance (hers alone to know); the toll comes out of her fee credit",
          a.balance() == (5_000_000 - 1_750_000) * S and a.fc_open.v == P.open_fee - prof.toll,
          f"{a.balance()}, fee credit {a.fc_open.v}")
    check("bob opens output 0 and not output 1", b.mine(cert, 0) and not b.mine(cert, 1))
    check("carol opens output 1 and not output 0", c.mine(cert, 1) and not c.mine(cert, 0))
    op = b.opening_of(cert, 0)
    check(f"bob's opening is {1.5 * S:g} dollars", op is not None and op[0] == 1_500_000 * S)
    check("alice can show one output's amount to anyone (disclosure)",
          hidden.disclose_ok(cert.body["outputs"][0], 1_500_000 * S, op[1].to_le_bytes().hex()))

    refused("carol folds bob's credit (her wallet cannot open it)", lambda: c.pay([], [lab.credit(cert, 0)]),
            "cannot open")
    check("carol cannot claim bob's credit with bob's nonce (the tag binds bob's account)",
          not addressed_to(P, cert.body["outputs"][0], c.account, {"claim": op[2].hex()}) and
          addressed_to(P, cert.body["outputs"][0], b.account, {"claim": op[2].hex()}))
    cb = b.pay([], [lab.credit(cert, 0)])
    check("bob folds his credit", b.balance() == 1_500_000 * S, str(b.balance()))
    refused("bob folds the same credit twice", lambda: b.pay([], [lab.credit(cert, 0)]))
    cc = b.pay([{"payee": c.account, "amount": 600_000 * S}])
    cf = c.pay([], [lab.credit(cert, 1), lab.credit(cc, 0)])
    check("carol folds two credits from two payers at once", c.balance() == 850_000 * S, str(c.balance()))

    refused("overspend (more than the balance)", lambda: b.pay([{"payee": a.account, "amount": 5_000_000 * S}]))
    if PROFILE == "coin":
        d = lab.open_account("dave", 12_000_000)
        refused("one payment over the coin cap, by an account that holds enough",
                lambda: d.pay([{"payee": b.account, "amount": prof.cap + 1}]), "fit the range")
        d.pay([{"payee": b.account, "amount": prof.cap}])
        check("a payment of exactly the coin cap goes through", d.balance() == 2_000_000, str(d.balance()))
    refused("an output of nothing", lambda: a.pay([{"payee": b.account, "amount": 0}]))
    refused("a fee below the toll", lambda: a.pay([{"payee": b.account, "amount": 1 if PROFILE == "coin" else prof.bands[0][0]}], fee=prof.toll - 1))

    body = json.loads(json.dumps(cert.body))
    vals = [d.get("c", d.get("amount")) for d in body["folds"]]
    check("the certified body passes Proof.check", Proof.check(P, cert.body, vals) is None)
    t = json.loads(json.dumps(body))
    t["outputs"][0]["c"], t["outputs"][1]["c"] = t["outputs"][1]["c"], t["outputs"][0]["c"]
    check("outputs swapped -> refused", Proof.check(P, t, vals) is not None, Proof.check(P, t, vals))
    t = json.loads(json.dumps(body))
    t["new_head"]["balance_c"] = body["old_head"]["balance_c"]
    check("new balance replaced -> refused", Proof.check(P, t, vals) is not None, Proof.check(P, t, vals))
    t = json.loads(json.dumps(body))
    t["zk"]["balance"] = "00" * 80
    check("balance proof garbled -> refused", Proof.check(P, t, vals) is not None, Proof.check(P, t, vals))
    t = json.loads(json.dumps(body))
    capkey = "rp" if COMPACT else "cap" if "cap" in t["zk"] else "band_hi"
    del t["zk"][capkey]
    check(f"{capkey} proof missing -> refused", Proof.check(P, t, vals) is not None, Proof.check(P, t, vals))
    if prof.bands:
        check("the banknote payment states its band in the open ($10 to $100)",
              body.get("band") == list(prof.bands[0]), str(body.get("band")))
        t = json.loads(json.dumps(body))
        t["band"] = list(prof.bands[1])
        check("band swapped to $100 to $1,000 -> refused", Proof.check(P, t, vals) is not None,
              Proof.check(P, t, vals))
        t = json.loads(json.dumps(body))
        del t["band"]
        check("band removed -> refused", Proof.check(P, t, vals) is not None, Proof.check(P, t, vals))
        refused("a banknote payment under $10 (a coin)",
                lambda: a.pay([{"payee": b.account, "amount": prof.bands[0][0] - 1}]))
    t = json.loads(json.dumps(body))
    t["outputs"][0]["amount"] = 1
    check("an open amount slipped into a hidden output -> refused", Proof.check(P, t, vals) is not None)
    check("a network that takes the other proof form refuses it",
          Proof.check(dataclasses.replace(P, compact_proofs=not COMPACT), body, vals) is not None)
    Popen = Params(**SMALL)
    check("an open network refuses a hidden body", Proof.check(Popen, body, vals) is not None)
    check("a hidden network refuses the other profile",
          Proof.check(Params(**SMALL, hidden_amounts=True, profile="banknote" if PROFILE == "coin" else "coin",
                             compact_proofs=COMPACT),
                      body, vals) is not None)

    forged = deser(ser(cert))
    forged.body["new_head"]["balance_c"] = forged.body["old_head"]["balance_c"]
    check("a certificate with a broken hidden proof is not evidence until signed",
          false_proof_signers(P, lab.roster, forged) is None)
    check("the honest certificate names no one as false proof", false_proof_signers(P, lab.roster, cert) is None)

    lab2 = Lab(Params(**SMALL), seats=40, seed=11)
    x, y = lab2.open_account("x", 1_000_000), lab2.open_account("y", 0)
    oc = x.pay([{"payee": y.account, "amount": 1_000}])
    y.pay([], [lab2.credit(oc, 0)])
    check("an open network pays and folds as before", y.head["balance"] == 1_000, str(y.head["balance"]))

    unit = 100_000 if PROFILE == "coin" else 20_000_000
    for name, order in (("credit, wire", (0, 1, 2)), ("wire, credit", (1, 0, 2)), ("wire, credit, wire", (1, 0, 2, 3))):
        cx = a.pay([{"payee": b.account, "amount": unit}])
        was = b.balance()
        fs = [lab.credit(cx, 0)] + [lab.wire(b.account, unit + k) for k in range(len(order) - 1)]
        use = [fs[i] for i in order][:2 if len(order) == 3 else 3]
        put = sum(unit if f["kind"] == "credit" else f["wire"]["amount"] for f in use)
        try:
            cm = b.pay([], use)
            got, why = b.balance() - was, cert_valid(P, lab.roster, cm)
        except Exception as e:
            got, why = None, f"{type(e).__name__}: {getattr(e, 'why', e)}"
        check(f"S16: folds in the order {name}", why is None and got is not None and 0 <= put - got <= prof.toll, f"{why}, {got} of {put}")

    dt = time.time() - t0
    ok = sum(RESULTS)
    print(f"\n{ok} of {len(RESULTS)} PASS · profile {PROFILE} · {dt:.0f} s (MEASURED, this container)")
    os.makedirs("results", exist_ok=True)
    with open(f"results/hidden_core_{PROFILE}{'_compact' if COMPACT else ''}.json", "w") as f:
        json.dump({"profile": PROFILE, "params": SMALL, "pass": ok, "total": len(RESULTS), "seconds": round(dt, 1)},
                  f, indent=1)
    sys.exit(0 if ok == len(RESULTS) else 1)

if __name__ == "__main__":
    main()
