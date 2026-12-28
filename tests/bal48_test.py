import json
import os
import statistics
import sys
import time

from nacl.signing import SigningKey

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import hidden as hd, zk
from ecash2.core import Lab, Params, Refused

RES, T0 = [], time.time()
D = 1_000_000

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (f"   {detail}" if detail != "" else ""), flush=True)

class Party:
    def __init__(self):
        self.sk = SigningKey.generate()
        self.vk = bytes(self.sk.verify_key)
        self.acct = hd.h("account-owner", self.vk).hex()

def genesis(p):
    return {"account": p.acct, "beacon": os.urandom(16).hex(), "epoch": 1, "index": 0, "balance_c": hd.ZERO_C,
            "fee_credit_c": hd.ZERO_C, "genesis": True}

Z = hd.Opening(0, zk.ZERO)

def size(p):
    return sum(len(x) // 2 if isinstance(x, str) else sum(len(y) // 2 for y in x) for x in p.values())

def one(prof, bits, compact, wire=5 * D, amt=2_500_000):
    a, b = Party(), Party()
    b0, p0, bal0, fc0, _ = hd.make_payment(prof, genesis(a), Z, Z, [], [("wire-1", wire)], [], compact=compact,
                                           bal_bits=bits)
    b1, p1, bal1, fc1, _ = hd.make_payment(prof, b0["new_head"], bal0, fc0, [], [], [(b.vk, b.acct, amt)],
                                           compact=compact, bal_bits=bits)
    return (b0, p0), (b1, p1), bal1

def ok_at(body, proofs, compact, bits):
    return hd.check(body, proofs, compact=compact, bal_bits=bits) is None and \
        hd.exact_why(body, proofs, compact=compact, bal_bits=bits) is None

def main():
    for bad in (50, 64, 0, "48"):
        try:
            Params(bal_bits=bad)
            check(f"Params(bal_bits={bad!r}) refused", False)
        except ValueError as e:
            check(f"Params(bal_bits={bad!r}) refused", True, e)
    check("default is 63 (today unchanged)", Params().bal_bits == 63 and hd.PROFILES["coin"].bal_bits == 63)

    sizes = {}
    for pname in ("coin", "banknote"):
        prof = hd.PROFILES[pname]
        amt = 2_500_000 if pname == "coin" else 20 * D
        wire = 5 * D if pname == "coin" else 50 * D
        for compact in (False, True):
            form = "compact" if compact else "separate"
            got = {}
            for bits in (63, 48):
                (b0, p0), (b1, p1), _ = one(prof, bits, compact, wire, amt)
                good = ok_at(b0, p0, compact, bits) and ok_at(b1, p1, compact, bits)
                other = 48 if bits == 63 else 63
                cross = not ok_at(b1, p1, compact, other) and not ok_at(b0, p0, compact, other)
                check(f"{pname}, {form}, {bits} bits: opening and payment accepted; refused by a {other}-bit network",
                      good and cross)
                got[bits] = size(p1)
            sizes[(pname, form)] = got
            if compact:
                check(f"{pname}, {form}: proofs of a payment no larger at 48 bits (padded to a power of two)",
                      got[48] <= got[63], f"{got[63]} -> {got[48]} bytes ({got[48] / got[63]:.3f})")
            else:
                check(f"{pname}, {form}: proofs of a payment shrink at 48 bits (DERIVED from the encodings)",
                      got[48] < got[63], f"{got[63]} -> {got[48]} bytes ({got[48] / got[63]:.3f})")

    s63, s48 = zk.range_size(63), zk.range_size(48)
    exp = sizes[("coin", "separate")][63] - 4 * (s63 - s48)
    check("coin, separate: saving is exactly four range proofs of 15 bits", sizes[("coin", "separate")][48] == exp,
          f"{s63 - s48} bytes each")

    from ecash2 import compact as cpk
    rows, gain = [], []
    for pname in ("coin", "banknote"):
        prof = hd.PROFILES[pname]
        band = prof.bands[0] if prof.bands else None
        for n in range(0, hd.MAX_OUTPUTS + 1):
            w63 = hd._widths(hd.with_bits(prof, 63), n, band if n else None, False)
            w48 = hd._widths(hd.with_bits(prof, 48), n, band if n else None, False)
            if sum(w63) > cpk.MAXN:
                continue
            p63, p48 = cpk._size(w63), cpk._size(w48)
            rows.append((pname, n, sum(w63), p63, sum(w48), p48))
            if p48 < p63:
                gain.append((pname, n))
    check("compact form: outputs at which 48 bits shortens the padded proof (DERIVED)", True,
          ", ".join(f"{p} n={n}" for p, n in gain) or "none")
    RES[-1]["rows"] = rows

    prof = hd.replace(hd.PROFILES["coin"], cap=2 ** 62)
    a, b = Party(), Party()
    top = 2 ** 48 - 1
    try:
        hd.make_payment(prof, genesis(a), Z, Z, [], [("w", top + prof.open_fee + prof.toll)], [], bal_bits=48)
        check("balance 2**48 - 1 (about $281.47 million, DERIVED) can be proved at 48 bits", True)
    except zk.ZkError as e:
        check("balance 2**48 - 1 (about $281.47 million, DERIVED) can be proved at 48 bits", False, e)
    try:
        hd.make_payment(prof, genesis(a), Z, Z, [], [("w", top + 1 + prof.open_fee + prof.toll)], [], bal_bits=48)
        check("balance 2**48 cannot be proved at 48 bits", False)
    except zk.ZkError as e:
        check("balance 2**48 cannot be proved at 48 bits", True, e)
    b0, p0, _, _, _ = hd.make_payment(prof, genesis(a), Z, Z, [], [("w", top + 1 + prof.open_fee + prof.toll)], [],
                                      bal_bits=63)
    check("... and a 63-bit body holding it is refused by a 48-bit network", not ok_at(b0, p0, False, 48))

    for compact in (False, True):
        a, b = Party(), Party()
        coin = hd.PROFILES["coin"]
        b0, p0, bal0, fc0, _ = hd.make_payment(coin, genesis(a), Z, Z, [], [("w", 5 * D)], [], compact=compact,
                                               bal_bits=48)
        b1, p1, *_ = hd.make_payment(coin, b0["new_head"], bal0, fc0, [], [], [(b.vk, b.acct, 100)], closing=True,
                                     compact=compact, bal_bits=48)
        form = "compact" if compact else "separate"
        check(f"closing test, {form}, 48 bits: shrink holds at 48, not at 63",
              hd.shrink_ok(b1, p1, compact, 48) and not hd.shrink_ok(b1, p1, compact, 63) and ok_at(b1, p1, compact, 48))

    times = {}
    for compact in (False, True):
        for bits in (63, 48):
            _, (b1, p1), _ = one(hd.PROFILES["coin"], bits, compact)
            ts = []
            for _ in range(15):
                t = time.perf_counter()
                hd.check(b1, p1, compact=compact, bal_bits=bits)
                ts.append(time.perf_counter() - t)
            times[(compact, bits)] = statistics.median(ts) * 1000
    for compact in (False, True):
        form = "compact" if compact else "separate"
        a63, a48 = times[(compact, 63)], times[(compact, 48)]
        check(f"coin, {form}: one checker's proof check, 63 -> 48 bits (MEASURED, median of 15)", a48 < a63 * 1.05,
              f"{a63:.1f} ms -> {a48:.1f} ms ({a48 / a63:.2f})")

    for bits in (63, 48):
        P = Params(n=5, m=7, v=5, u=4, hidden_amounts=True, profile="coin", call_timeout=60.0, bal_bits=bits)
        L = Lab(P, seats=12, seed=5, stake=22_000_000)
        a, b, c = L.open_account("a", 5 * D), L.open_account("b", 0), L.open_account("c", 0)
        try:
            x = a.pay([{"payee": b.account, "amount": 2 * D}])
            y = b.pay([{"payee": c.account, "amount": D // 2}], [L.credit(x, 0)])
            bb = len(y.body["zk"]["bal"]) // 2 if "bal" in y.body["zk"] else None
            check(f"lab, {bits} bits: payment and fold accepted end to end", y is not None,
                  f"bal proof {bb} bytes")
        except Refused as e:
            check(f"lab, {bits} bits: payment and fold accepted end to end", False, e)

    n = sum(r["pass"] for r in RES)
    print(f"\n{n} of {len(RES)} passed, {time.time() - T0:.1f} s")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "bal48_test.json")
    with open(out, "w") as f:
        json.dump({"checks": RES, "seconds": round(time.time() - T0, 1)}, f, indent=1)
    return 0 if n == len(RES) else 1

if __name__ == "__main__":
    sys.exit(main())
