import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nacl.public import SealedBox
from ecash2.core import Lab, Params, ser, is_hidden
from ecash2 import hidden

SMALL = dict(n=5, m=7, v=5, u=4)
RESULTS = []

def figure_in(fig: bytes, blob: bytes) -> bool:

    return re.search(rb"(?<![0-9a-fA-F])" + re.escape(fig) + rb"(?![0-9a-fA-F])", blob) is not None

def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

def s25(P, lab, a, b):

    from nacl.public import SealedBox as SB
    honest_seal = hidden.seal
    forms = {"older seal": lambda vk, v, r, n: honest_seal(vk[0] if isinstance(vk, tuple) else vk, v, r, n),
             "older seal padded to the new length": lambda vk, v, r, n: SB(hidden.x_pk(vk[0])).encrypt(hidden.canon(
                 {"v": v, "r": r.to_le_bytes().hex(), "n": n.hex()}).ljust(hidden.SEALED_KEM // 2 - 48, b" ")).hex()}
    out = [{"payee": b.account, "amount": 300_000}]
    for on in (False, True):
        P.fixes["seal_kem_only"] = on
        for name, f in forms.items():
            x = lab.open_account("x" + name + str(on), 2_000_000)
            hidden.seal = f
            try:
                cert = x.pay(out)
                how = "opens" if b.opening_of(cert, 0) is not None else "does not open for bob"
            except Exception as e:
                how = "refused: " + str(getattr(e, "why", e))
            finally:
                hidden.seal = honest_seal
            good = how == "opens" if not on else not how.startswith("opens")
            if on and name == "older seal":
                good = "quantum-safe seal" in how or "refused" in how
            check(f"S25 {'on' if on else 'off'}, {name}", good, how)
    ok = a.pay(out)
    check("S25 on: an honest payment is sealed the new way and opens", b.opening_of(ok, 0) is not None)
    start = lab.roster.current() + 1
    for q in {id(x): x for x in [P, lab.P, b.P] + [c.P for c in lab.net.checkers.values()]}.values():
        q.pq_seal_from = start
    old = lab.open_account("before", 2_000_000)
    hidden.seal = forms["older seal"]
    try:
        c0 = old.pay(out)
    finally:
        hidden.seal = honest_seal
    lab.tick()
    was = b.balance()
    b.pay([], [lab.credit(c0, 0)])
    check("S25: a credit from before the starting epoch still folds after it", b.balance() == was + 300_000)

def main():
    t0 = time.time()
    rows = {}

    for pq in (False, True):
        P = Params(**SMALL, hidden_amounts=True, profile="coin", pq_seal=pq)
        lab = Lab(P, seats=40, seed=11, stake=22_000_000)
        a = lab.open_account("alice", 5_000_000)
        b = lab.open_account("bob", 0)
        c = lab.open_account("carol", 0)
        t = time.perf_counter()
        cert = a.pay([{"payee": b.account, "amount": 1_500_000}, {"payee": c.account, "amount": 250_000}])
        rows["pay_s_" + ("pq" if pq else "x25519")] = round(time.perf_counter() - t, 2)
        outs = cert.body["outputs"]
        rows["sealed_bytes_" + ("pq" if pq else "x25519")] = [len(o["sealed"]) // 2 for o in outs]
        rows["cert_bytes_" + ("pq" if pq else "x25519")] = len(ser(cert))
        if not pq:
            continue
        addr = lab.roster.payee_keys[b.account]
        check("payee address carries Ed25519 key and ML-KEM-768 key", isinstance(addr, tuple) and len(addr[0]) == 32
              and len(addr[1]) == 1184, f"{len(addr[0])} + {len(addr[1])} bytes")
        blob = ser(cert)
        check("the payment is hidden; no amount and no payee account in what the checkers see",
              is_hidden(cert.body) and not figure_in(b"1500000", blob) and not figure_in(b"250000", blob) and
              b.account.encode() not in blob and c.account.encode() not in blob)
        check("both outputs sealed the same length (no output stands out)", len({len(o["sealed"]) for o in outs}) == 1,
              str(rows["sealed_bytes_pq"]))
        check("bob opens his output and only his", b.opening_of(cert, 0) is not None and b.opening_of(cert, 1) is None)
        check("carol opens hers", c.opening_of(cert, 1) is not None and c.opening_of(cert, 1)[0] == 250_000)
        b.pay([], [lab.credit(cert, 0)])
        c.pay([], [lab.credit(cert, 1)])
        check("bob folds his credit: balance 1.50", b.balance() == 1_500_000, str(b.balance()))
        check("carol folds hers: balance 0.25", c.balance() == 250_000, str(c.balance()))

        sk = b.owner._signing_key
        inner = SealedBox(hidden.x_sk(sk)).decrypt(bytes.fromhex(outs[0]["sealed"]))
        check("past X25519 the opening is still sealed: ML-KEM ciphertext and encrypted opening only",
              inner[:1] == hidden.PQ_MARK and b"1500000" not in inner and b'"v"' not in inner, f"{len(inner)} bytes")
        ek2, dk2 = hidden.kem_keys(c.owner._signing_key)
        from nacl.secret import SecretBox
        ct = inner[1:1 + hidden.KEM_CT]
        try:
            k = hidden._kem().decaps(dk2, ct)
            SecretBox(hidden._box_key(k, ct)).decrypt(inner[1 + hidden.KEM_CT:])
            ok = False
        except Exception:
            ok = True
        check("with the wrong ML-KEM secret the opening does not decrypt", ok)

        r = hidden.zk.rand_scalar()
        old_out = {"tag": hidden.payee_tag(b.account, b"n" * 32), "c": hidden.cx(hidden.zk.commit(7, r)[0]),
                   "sealed": hidden.seal(addr[0], 7, r, b"n" * 32)}
        check("an X25519-only output still opens for its payee", hidden.unseal(sk, b.account, old_out) is not None)
        lab2 = Lab(P, seats=40, seed=12, stake=2_000_000_000)
        s25(P, lab2, lab2.open_account("alice", 5_000_000), lab2.open_account("bob", 0))
    rows["added_bytes_per_output"] = rows["sealed_bytes_pq"][0] - rows["sealed_bytes_x25519"][0]
    total = time.time() - t0
    passed = sum(RESULTS)
    print(json.dumps(rows))
    print(f"{'ALL PASS' if passed == len(RESULTS) else 'FAILURES'}: {passed} of {len(RESULTS)} in {total:.1f} s")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "pq_seal_test.json")
    with open(out, "w") as f:
        json.dump({"passed": passed, "total": len(RESULTS), "seconds": round(total, 1), "rows": rows}, f, indent=1)
    return 0 if passed == len(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
