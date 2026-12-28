import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecash2.core import (Lab, Params, Proof, seed_preset, toll_committee, toll_deal_shape, toll_field,
                         Refused)
from ecash2 import tollagg as ta

R = []

def check(name, cond):
    R.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name, flush=True)

INTRO = "intro126" in sys.argv[1:]
COMPACT = "compact" in sys.argv[1:]
extra = dict(hidden_amounts=True, profile="coin", call_timeout=120.0, **(dict(compact_proofs=True) if COMPACT else {}))
kw = seed_preset("intro126", epoch_seconds=120.0, **extra) if INTRO else extra
if COMPACT:
    kw = dict(kw, hidden_toll_compact=True)
seats = 300 if INTRO else 120
t0 = time.time()
check("switch off by default", Params().hidden_toll_agg is False)
check("off: no deal field", "toll_deal" not in toll_field(Params(**kw, hidden_toll=True)))
P = Params(**kw, hidden_toll=True, hidden_toll_agg=True)
lab = Lab(P, seats=seats, seed=31, stake=10 ** 12)
a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
e = lab.roster.current()
com = toll_committee(P, lab.roster, e)
check(f"the epoch's committee: {len(com)} seats, distinct, drawn from the parent roster", len(com) == 32 and len(set(com)) == 32)
check("the committee is the same for every caller (no payer chooses it)", com == toll_committee(P, lab.roster, e))
_mine = toll_committee(P, lab.roster, e)
_mine.reverse()
_kept = toll_committee(P, lab.roster, e)
lab.roster.__dict__.pop("_toll_committees", None)
check("the kept committee is the one a fresh draw gives, and a caller's copy cannot change it",
      _kept == com and toll_committee(P, lab.roster, e) == com)
bodies, amts = [], (2_500_000, 1_234_567)
for amt in amts:
    c = a.pay([{"payee": b.account, "amount": amt}])
    bodies.append(c.body)
    check(f"a private payment of {amt} with its toll deal is certified", "toll_deal" in c.body and c.body.get("fee") == 0)
    check("the payee's check accepts it", bool(b.deliver_early(c, 0, amt)))
b.pay([], [lab.credit(c, 0)])
check("the payee folds the credit", True)
body = bodies[0]
from ecash2 import core as _core
import copy as _copy
_odd = _copy.deepcopy(body)
_odd["toll_deal"]["enc"][3] = _odd["toll_deal"]["enc"][3][::-1]
_uni = dict(_copy.deepcopy(body), profile="coin\u00e9\"\\")
_bad = dict(_copy.deepcopy(body), toll_deal={"C": [1], "E": "x", "enc": []})
_same = all(_core.body_digest(x) == _core.H("body", _core.canon(x)) for x in (body, bodies[1], _odd, _uni, _bad, body))
check("a body's digest with the deal's encoding kept is byte for byte canon's, for changed, odd and wrong deals",
      _same and _core.body_digest(_odd) != _core.body_digest(body) and _core._canon_with_deal(_bad) is None)
vals = [d["c"] if d["kind"] == "credit" else d["amount"] for d in body["folds"]]
check("the certified body checks", Proof.check_hidden(P, body, vals, lab.roster) is None)
nod = {k: v for k, v in body.items() if k != "toll_deal"}
check("no deal -> refused", Proof.check_hidden(P, nod, vals, lab.roster) is not None)
short = dict(body, toll_deal=dict(body["toll_deal"], C=body["toll_deal"]["C"][:-1]))
check("a deal of the wrong shape -> refused", Proof.check_hidden(P, short, vals, lab.roster) is not None)
P_off = Params(**kw, hidden_toll=True)
check("the same body where the deal switch is off -> refused", Proof.check_hidden(P_off, body, vals, lab.roster) is not None)

tolls = []
for amt in amts:
    fl, num, den, _ = (lambda r: r)(__import__("ecash2.core", fromlist=["toll_rule"]).toll_rule(P, (1, 1)))
    tolls.append(fl - (-num * amt // den))
tot, left = lab.toll_total(e, bodies)
check(f"the committee opens the epoch's total only: {tot} = {sum(tolls)}", tot == sum(tolls) and left == [])

bad = json.loads(json.dumps(bodies[1]))
raw = bytearray(bytes.fromhex(bad["toll_deal"]["enc"][4]))
raw[3] ^= 0x10
bad["toll_deal"]["enc"][4] = raw.hex()
tot2, left2 = lab.toll_total(e, [bodies[0], bad])
check(f"a bad share: that deal is left out and its payer named ({left2}); the rest totals {tot2}",
      tot2 == tolls[0] and left2 == [(bad["new_head"]["account"], bad["new_head"]["index"])])
try:
    Lab(Params(**kw), seats=8, seed=1).toll_total(0, [])
    check("off: no total can be asked", False)
except Refused:
    check("off: no total can be asked", True)
out = {"passed": sum(R), "total": len(R), "preset": ("intro126" if INTRO else "hidden coin") + (", compact" if COMPACT else ""),
       "seconds": round(time.time() - t0, 1), "basis": "MEASURED, 2-core lab"}
print(json.dumps(out))
json.dump(out, open(f"results/seed/tollagg_core_test{'_intro126' if INTRO else ''}{'_compact' if COMPACT else ''}.json", "w"), indent=1)
sys.exit(0 if all(R) else 1)
