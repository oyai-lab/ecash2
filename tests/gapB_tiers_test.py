import json
import os
import statistics
import sys
import time

from nacl.signing import SigningKey

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import hidden as hd, zk
from ecash2.core import Params, band_stake, USD_RATE

RES, T0 = [], time.time()
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gapB", "tiers_test.json")
D = 1_000_000
T = hd.TIERS_2800

def check(name, ok, detail=""):
    RES.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (": " + str(detail) if detail != "" else ""), flush=True)

def refuses(f, tag=None):
    try:
        f()
    except (ValueError, zk.ZkError) as e:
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

def pay_hidden(prof, amt, compact, band=None):
    a, b = Party(), Party()
    b0, p0, bal0, fc0, _ = hd.make_payment(prof, genesis(a), Z, Z, [], [("wire-1", amt + 10 * D)], [], compact=compact)
    b1, p1, _, _, _ = hd.make_payment(prof, b0["new_head"], bal0, fc0, [], [], [(b.vk, b.acct, amt)],
                                      compact=compact, band=band)
    return b1, p1

def ok_at(body, proofs, compact):
    return hd.check(body, proofs, compact=compact) is None and hd.exact_why(body, proofs, compact=compact) is None

def t_profile():
    b = T.bands
    check("profile.four_bands", [x[0] for x in b] == [1, 10 * D, 100 * D, 1_000 * D] and b[-1][1] == T.cap, b)
    check("profile.banknote_bands_as_2800", b[1:] == hd.BANKNOTE_2800.bands, b[1:])
    check("profile.coin_band_tops_at_coin_cap", b[0][1] == hd.COIN.cap - 1, b[0])
    check("profile.touch_no_overlap", all(b[k][1] + 1 == b[k + 1][0] for k in range(len(b) - 1)) and hd.apart(b) == b)
    check("profile.bits_cover_cap", 2 ** T.out_bits >= T.cap > 2 ** (T.out_bits - 1), (T.out_bits, T.cap))
    for edge in (10 * D, 100 * D, 1_000 * D):
        fits = [x for x in b if x[0] <= edge <= x[1]]
        check(f"profile.{edge // D}_upper_band_only", fits == [x for x in b if x[0] == edge], fits)
    check("profile.params_takes_it", Params(profile="tiers_2800", payment_cap=2_800 * D).profile == "tiers_2800")
    check("profile.needs_its_cap", *refuses(lambda: Params(profile="tiers_2800"), "2,800"))
    check("profile.no_third_band",
          *refuses(lambda: Params(profile="tiers_2800", payment_cap=2_800 * D, third_band=True), "third band"))

def t_proofs():
    for compact in (False, True):
        form = "compact" if compact else "separate"
        for amt in (500_000, 5 * D, 10 * D - 1, 10 * D, 50 * D, 500 * D, 2_000 * D, 2_800 * D):
            body, proofs = pay_hidden(T, amt, compact)
            want = [x for x in T.bands if x[0] <= amt <= x[1]][0]
            check(f"proofs.{form}.{amt}", ok_at(body, proofs, compact) and tuple(body["band"]) == want,
                  body.get("band"))
        check(f"proofs.{form}.over_cap_cannot_be_made", *refuses(lambda: pay_hidden(T, 2_800 * D + 1, compact)))
        bad = refuses(lambda: pay_hidden(T, 5 * D, compact, band=(10 * D, 99_999_999)))
        if bad[0]:
            check(f"proofs.{form}.coin_in_banknote_band_refused", True, bad[1])
        else:
            body, proofs = pay_hidden(T, 5 * D, compact, band=(10 * D, 99_999_999))
            check(f"proofs.{form}.coin_in_banknote_band_refused", not ok_at(body, proofs, compact), "made, does not check")

def t_widths():

    for amt, bits in ((5 * D, 24), (50 * D, 27), (500 * D, 30), (2_000 * D, 32)):
        body, proofs = pay_hidden(T, amt, False)
        size = len(proofs["out"][0]) // 2
        check(f"widths.{amt // D}_outputs_{bits}_bits", size == hd.zk.range_size(bits) and ok_at(body, proofs, False),
              (size, hd.zk.range_size(bits)))
    wide = hd.replace(T, band_out=False, name="tiers_2800")
    for compact in (False, True):
        body, proofs = pay_hidden(wide, 5 * D, compact)
        check(f"widths.{'compact' if compact else 'separate'}.32_bit_coin_outputs_refused",
              not ok_at(body, proofs, compact), "made at 32 bits, read at 24")

def t_stake():
    P = Params(profile="tiers_2800", payment_cap=2_800 * D, hidden_amounts=True)
    coin, _ = pay_hidden(T, 5 * D, True)
    note, _ = pay_hidden(T, 500 * D, True)
    sc, sn = band_stake(P, coin, USD_RATE), band_stake(P, note, USD_RATE)
    check("stake.coin_locks_10", sc == 10 * D - 1, sc)
    check("stake.banknote_locks_band_top", sn == 999_999_999, sn)
    Pc = Params(profile="coin", hidden_amounts=True)
    coin_c, _ = pay_hidden(hd.COIN, 5 * D, True)
    check("stake.coin_profile_locks_10", band_stake(Pc, coin_c, USD_RATE) == 10 * D, band_stake(Pc, coin_c, USD_RATE))

def bench(rounds=31):
    arms = {("coin", 5 * D): hd.COIN, ("tiers_2800", 5 * D): T,
            ("banknote_2800", 500 * D): hd.BANKNOTE_2800, ("tiers_2800", 500 * D): T}
    made = {(n, a, c): pay_hidden(p, a, c) for (n, a), p in arms.items() for c in (False, True)}
    ts = {k: [] for k in made}
    for _ in range(rounds):
        for k, (body, proofs) in made.items():
            t0 = time.perf_counter()
            hd.check(body, proofs, compact=k[2])
            ts[k].append(time.perf_counter() - t0)
    t = {k: statistics.median(v) * 1000 for k, v in ts.items()}
    r = {}
    for c in (False, True):
        form = "compact" if c else "separate"
        r[f"coin_5/{form}"] = round(t[("tiers_2800", 5 * D, c)] / t[("coin", 5 * D, c)], 3)
        r[f"banknote_500/{form}"] = round(t[("tiers_2800", 500 * D, c)] / t[("banknote_2800", 500 * D, c)], 3)
    check("latency.banknote_within_10_percent", all(v <= 1.10 for k, v in r.items() if k.startswith("banknote")), r)
    check("latency.coin_within_10_percent", all(v <= 1.10 for k, v in r.items() if k.startswith("coin")), r)
    return {"check_ms": {f"{k[0]}/${k[1] // D}/{'compact' if k[2] else 'separate'}": round(v, 2) for k, v in t.items()},
            "ratio_tiers_over_single": r, "rounds": rounds}

def main():
    t_profile()
    t_proofs()
    t_widths()
    t_stake()
    lat = bench(int(os.environ.get("GAPB_ROUNDS", "31")))
    npass = sum(x["pass"] for x in RES)
    print(f"\n{npass} of {len(RES)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"pass": npass, "of": len(RES), "checks": RES, "latency": lat, "seconds": round(time.time() - T0, 1),
               "basis": "MEASURED, lab, one process, 2-core cloud container"}, open(OUT, "w"), indent=1)
    return npass == len(RES)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
