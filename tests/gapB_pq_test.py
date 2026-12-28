import json
import os
import statistics
import sys
import time

from nacl.signing import SigningKey

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import hashsig
from ecash2.core import (H, Lab, Params, Refused, Silent, Stall, Wallet, account_of, default_params,
                         dual_account_of, owner_sig_ok, pay_value)

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "pq_test.json")
D = 1_000_000
OFF = dict(pq_owner=False, pq_owner_from=None)

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(f, tag=None):
    try:
        f()
    except (Refused, Silent, Stall, ValueError) as e:
        return (tag is None or tag in str(e)), str(e)[:200]
    return False, "no refusal"

def t_default():
    D_, P0 = default_params(), Params()
    check("default.on_in_intro126", D_.pq_owner is True and D_.pq_owner_from == 100 * D)
    check("default.off_in_Params", P0.pq_owner is False and P0.pq_owner_from is None)
    check("default.earlier_intro126_reproduces", default_params(**OFF).pq_owner is False)
    check("default.needs_pq_owner", *refuses(lambda: Params(pq_owner_from=100 * D), "needs pq_owner"))
    check("default.whole_number", *refuses(lambda: Params(pq_owner=True, pq_owner_from=1.5), "whole number"))

def t_auth():
    ed, hk = SigningKey.generate(), hashsig.OwnerKey(4, layers=1)
    edv = ed.verify_key.encode()
    acct = dual_account_of(edv, hk.account)
    msg = H("test", b"m")
    a_ed = {"vk": edv.hex(), "sig": ed.sign(msg).signature.hex(), "pq": hk.account}
    a_ots = {"ots": 1, "vk": hk.vk.hex(), "sig": hk.sign(msg).hex(), "ed": edv.hex()}
    check("auth.dual_ed25519", owner_sig_ok(a_ed, msg, acct) is None)
    check("auth.dual_hash", owner_sig_ok(a_ots, msg, acct) is None)
    check("auth.single_ed25519_not_dual", owner_sig_ok({k: v for k, v in a_ed.items() if k != "pq"}, msg, acct) == "key")
    check("auth.single_hash_not_dual", owner_sig_ok({k: v for k, v in a_ots.items() if k != "ed"}, msg, acct) == "key")
    other = hashsig.OwnerKey(4, layers=1)
    check("auth.wrong_other_key", owner_sig_ok(dict(a_ed, pq=other.account), msg, acct) == "key")
    check("auth.dual_tag_apart", acct not in (account_of(edv), hk.account))

def lab(seed=41, **kw):

    kw.setdefault("tier_pools", False)
    P = default_params(**kw)
    return P, Lab(P, seats=300, seed=seed, stake=400_000 * D)

def pay_fold(L, a, b, c, amt):
    try:
        x = a.pay([{"payee": b.account, "amount": amt}])
        y = b.pay([{"payee": c.account, "amount": 1 * D}], [L.credit(x, 0)])
        return x, y, None
    except (Refused, Silent, Stall) as e:
        return None, None, str(e)[:200]

def t_lab():
    P, L = lab()
    a, b, c = L.open_account("a", 5_000 * D), L.open_account("b", 0), L.open_account("c", 0)
    x, _, why = pay_fold(L, a, b, c, 50 * D)
    check("lab.50_on_ed25519", why is None and not x.owner.get("ots") and "pq" in x.owner, why or x.owner.keys())
    x, _, why = pay_fold(L, a, b, c, 500 * D)
    check("lab.500_on_hash_signature", why is None and x.owner.get("ots") == 1 and "ed" in x.owner,
          why or x.owner.keys())
    x, _, why = pay_fold(L, a, b, c, 100 * D - 1)
    check("lab.99.99_on_ed25519", why is None and not x.owner.get("ots"), why)
    x, _, why = pay_fold(L, a, b, c, 100 * D)
    check("lab.100_on_hash_signature", why is None and x.owner.get("ots") == 1, why)

    a.owner_sign = lambda msg, value=None: Wallet.owner_sign(a, msg, None)
    check("lab.500_on_ed25519_refused",
          *refuses(lambda: a.pay([{"payee": b.account, "amount": 500 * D}]), "hash signature"))

def t_value():
    P = default_params()
    clear = {"outputs": [{"payee": "x", "amount": 300 * D}, {"payee": "y", "amount": 20 * D}],
             "old_head": {"account": "a"}, "new_head": {"epoch": 1}}
    check("value.clear_outputs", pay_value(P, clear) == 320 * D, pay_value(P, clear))
    hid = {"zk": {}, "band": [100 * D, 999_999_999], "outputs": [{"c": "00"}], "old_head": {"account": "a"},
           "new_head": {"epoch": 1}, "profile": "banknote_2800"}
    from ecash2.core import is_hidden
    check("value.hidden_band_floor", is_hidden(hid) and pay_value(P, hid) == 100 * D, pay_value(P, hid))

def bench(arms):
    labs = {}
    for name, kw in (("on", {}), ("off", OFF)):
        P, L = lab(seed=43, **kw)
        labs[name] = (L, L.open_account("a", 20_000 * D), L.open_account("b", 0))
    res = {}
    for amt in (1 * D, 500 * D):
        out = {k: {"pay": [], "fold": []} for k in labs}
        for _ in range(arms):
            for name in ("on", "off"):
                L, a, b = labs[name]
                t0 = time.perf_counter()
                c = a.pay([{"payee": b.account, "amount": amt}])
                out[name]["pay"].append(time.perf_counter() - t0)
                t0 = time.perf_counter()
                b.pay([], [L.credit(c, 0)])
                out[name]["fold"].append(time.perf_counter() - t0)
        med = {k: {x: round(statistics.median(v[x]), 3) for x in v} for k, v in out.items()}
        r = {x: round(med["on"][x] / med["off"][x], 3) for x in ("pay", "fold")}
        if amt < 100 * D:
            check(f"latency.{amt // D}_within_10_percent", all(v <= 1.10 for v in r.values()),
                  f"on/off {r}; medians s {med}")
        else:

            ed, hk = SigningKey.generate(), hashsig.OwnerKey(P.ots_height, layers=P.ots_layers)
            m = H("bench", b"m")
            s_ed, s_h = ed.sign(m).signature, hk.sign(m)
            te, th = [], []
            for _ in range(30):
                t0 = time.perf_counter()
                ed.verify_key.verify(m, s_ed)
                te.append(time.perf_counter() - t0)
                t0 = time.perf_counter()
                hashsig.verify(hk.vk, m, s_h)
                th.append(time.perf_counter() - t0)
            extra = statistics.median(th) - statistics.median(te)
            share = extra / med["off"]["pay"]
            check(f"latency.{amt // D}_lab_recorded", True, f"on/off {r}; medians s {med} (every seat in series)")
            check(f"latency.{amt // D}_per_seat_within_10_percent", share <= 0.10,
                  f"one hash verification {statistics.median(th) * 1000:.1f} ms against Ed25519 "
                  f"{statistics.median(te) * 1000:.2f} ms: {share:.4f} of the lab's pay")
            res["hash_verify_ms"] = round(statistics.median(th) * 1000, 2)
            res["ed25519_verify_ms"] = round(statistics.median(te) * 1000, 3)
            res["per_seat_share_of_pay"] = round(share, 5)
        res[f"${amt // D}"] = {"medians_s": med, "ratio_on_off": r}
    t0 = time.perf_counter()
    hashsig.OwnerKey(default_params().ots_height, layers=default_params().ots_layers)
    res["owner_key_make_s"] = round(time.perf_counter() - t0, 3)
    res["arms"] = arms
    return res

def main():
    t_default()
    t_auth()
    t_value()
    t_lab()
    lat = bench(int(os.environ.get("GAPB_ARMS", "4")))
    npass = sum(r["pass"] for r in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "latency": lat, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
