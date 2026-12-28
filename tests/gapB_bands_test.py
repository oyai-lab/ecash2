import json
import os
import statistics
import sys
import time

from nacl.signing import SigningKey

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import hidden as hd, zk
from ecash2.core import Lab, Params, Refused, Silent, Stall, default_params

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "bands_test.json")
D = 1_000_000
EARLIER = dict(payment_cap=1_000_000_000, profile="banknote")

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(f, tag=None):
    try:
        f()
    except (Refused, Silent, Stall, ValueError, zk.ZkError) as e:
        return (tag is None or tag in str(e)), str(e)[:160]
    return False, "no refusal"

class Party:
    def __init__(self):
        self.sk = SigningKey.generate()
        self.vk = bytes(self.sk.verify_key)
        self.acct = hd.h("account-owner", self.vk).hex()

def genesis(p):
    return {"account": p.acct, "beacon": os.urandom(16).hex(), "epoch": 1, "index": 0, "balance_c": hd.ZERO_C,
            "fee_credit_c": hd.ZERO_C, "genesis": True}

Z = hd.Opening(0, zk.ZERO)

def pay_hidden(prof, amt, compact, band=None, wire=None):
    a, b = Party(), Party()
    wire = wire or amt + 10 * D
    b0, p0, bal0, fc0, _ = hd.make_payment(prof, genesis(a), Z, Z, [], [("wire-1", wire)], [], compact=compact)
    b1, p1, _, _, _ = hd.make_payment(prof, b0["new_head"], bal0, fc0, [], [], [(b.vk, b.acct, amt)],
                                      compact=compact, band=band)
    return b1, p1

def ok_at(body, proofs, compact):
    return hd.check(body, proofs, compact=compact) is None and hd.exact_why(body, proofs, compact=compact) is None

def t_default():
    D_, P0 = default_params(), Params()
    check("default.intro126_to_2800", D_.payment_cap == 2_800 * D == D_.table_cap and D_.profile == "banknote_2800",
          (D_.payment_cap, D_.table_cap, D_.profile))
    check("default.Params_unchanged", P0.payment_cap == 1_000 * D and P0.profile == "banknote")
    check("default.earlier_intro126_reproduces", default_params(**EARLIER).payment_cap == 1_000 * D)
    check("default.2800_needs_its_cap", *refuses(lambda: Params(profile="banknote_2800"), "banknote_2800"))
    check("default.2800_no_third_band",
          *refuses(lambda: Params(profile="banknote_2800", payment_cap=2_800 * D, third_band=True), "third band"))

def t_profile():
    p = hd.BANKNOTE_2800
    b = p.bands
    check("profile.three_bands", [x[0] for x in b] == [10 * D, 100 * D, 1_000 * D] and b[-1][1] == p.cap, b)
    check("profile.first_two_as_before", b[:2] == hd.apart(hd.BANKNOTE.bands + ((1_000 * D, 0),))[:2], b[:2])
    check("profile.touch_no_overlap", all(b[k][1] + 1 == b[k + 1][0] for k in range(len(b) - 1)) and hd.apart(b) == b)
    check("profile.bits_cover_cap", 2 ** p.out_bits >= p.cap > 2 ** (p.out_bits - 1), (p.out_bits, p.cap))
    for edge in (100 * D, 1_000 * D):
        fits = [x for x in b if x[0] <= edge <= x[1]]
        check(f"profile.{edge // D}_upper_band_only", fits == [x for x in b if x[0] == edge], fits)

def t_proofs():
    prof = hd.BANKNOTE_2800
    for compact in (False, True):
        form = "compact" if compact else "separate"
        for amt in (50 * D, 500 * D, 2_000 * D, 2_800 * D):
            body, proofs = pay_hidden(prof, amt, compact)
            want = [x for x in prof.bands if x[0] <= amt <= x[1]][0]
            check(f"proofs.{form}.{amt // D}", ok_at(body, proofs, compact) and tuple(body["band"]) == want
                  and "tcap" not in proofs, body.get("band"))
        check(f"proofs.{form}.over_cap_cannot_be_made",
              *refuses(lambda: pay_hidden(prof, 2_800 * D + 1, compact), "no band"))
        bad = refuses(lambda: pay_hidden(prof, 2_000 * D, compact, band=(100 * D, 999_999_999)))
        if bad[0]:
            check(f"proofs.{form}.wrong_band_refused", True, bad[1])
        else:
            body, proofs = pay_hidden(prof, 2_000 * D, compact, band=(100 * D, 999_999_999))
            check(f"proofs.{form}.wrong_band_refused", not ok_at(body, proofs, compact), "made, does not check")
        check(f"proofs.{form}.no_table_cap_proof_needed",
              hd.table_cap_needed(prof, prof.bands[-1], 1, 2_800 * D) == 0)

def lab(seed=23, **kw):

    kw.setdefault("tier_pools", False)
    P = default_params(**kw)
    return P, Lab(P, seats=300, seed=seed, stake=20_000 * D)

def paid_and_folded(L, a, b, c, amt):

    try:
        x = a.pay([{"payee": b.account, "amount": amt}])
        b.pay([{"payee": c.account, "amount": 10 * D}], [L.credit(x, 0)])
        return None
    except (Refused, Silent, Stall) as e:
        return str(e)[:200]

def t_lab():
    P, L = lab()
    a, b, c = L.open_account("a", 8_000 * D), L.open_account("b", 0), L.open_account("c", 0)
    for amt in (2_000 * D, 2_800 * D):
        why = paid_and_folded(L, a, b, c, amt)
        check(f"lab.clear_{amt // D}_paid_and_folded", why is None, why)
    why = paid_and_folded(L, a, b, c, 2_800 * D + 1)
    check("lab.over_2800_refused", why is not None and "cap" in why, why)
    P2, L2 = lab(seed=29, **EARLIER)
    a2, b2, c2 = L2.open_account("a", 6_000 * D), L2.open_account("b", 0), L2.open_account("c", 0)
    why = paid_and_folded(L2, a2, b2, c2, 2_000 * D)
    check("lab.earlier_refuses_2000", why is not None and "cap" in why, why)

def bench(arms):

    made = {(name, compact): pay_hidden(hd.PROFILES[name], 500 * D, compact)
            for name in ("banknote", "banknote_2800") for compact in (False, True)}
    ts = {k: [] for k in made}
    for _ in range(31):
        for k, (body, proofs) in made.items():
            t0 = time.perf_counter()
            hd.check(body, proofs, compact=k[1])
            ts[k].append(time.perf_counter() - t0)
    t = {k: statistics.median(v) * 1000 for k, v in ts.items()}
    chk = {("compact" if c else "separate"): round(t[("banknote_2800", c)] / t[("banknote", c)], 3)
           for c in (False, True)}
    check("latency.hidden_check_within_10_percent", all(v <= 1.10 for v in chk.values()),
          f"banknote_2800 / banknote {chk}; ms {{{', '.join(f'{k[0]}/{int(k[1])}: {v:.1f}' for k, v in t.items())}}}")

    labs = {}
    for name, kw in (("on", {}), ("off", EARLIER)):
        P, L = lab(seed=31, **kw)
        labs[name] = (L, L.open_account("a", 200 * D), L.open_account("b", 0))
    out = {k: {"pay": [], "fold": []} for k in labs}
    for _ in range(arms):
        for name in ("on", "off"):
            L, a, b = labs[name]
            t0 = time.perf_counter()
            c = a.pay([{"payee": b.account, "amount": 1 * D}])
            out[name]["pay"].append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            b.pay([], [L.credit(c, 0)])
            out[name]["fold"].append(time.perf_counter() - t0)
    med = {k: {x: round(statistics.median(v[x]), 3) for x in v} for k, v in out.items()}
    r = {x: round(med["on"][x] / med["off"][x], 3) for x in ("pay", "fold")}
    check("latency.clear_within_10_percent", all(v <= 1.10 for v in r.values()), f"on/off {r}; medians s {med}")
    return {"hidden_check_ms": {f"{k[0]}/{'compact' if k[1] else 'separate'}": round(v, 2) for k, v in t.items()},
            "hidden_check_ratio": chk, "clear_medians_s": med, "clear_ratio_on_off": r, "arms": arms}

def main():
    t_default()
    t_profile()
    t_proofs()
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
