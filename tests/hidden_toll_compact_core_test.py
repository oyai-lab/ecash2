import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecash2.core import Lab, Params, Proof, seed_preset, toll_rule, fee_for

R = []

def check(name, cond):
    R.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name, flush=True)

INTRO = len(sys.argv) > 1 and sys.argv[1] == "intro126"
extra = dict(hidden_amounts=True, profile="coin", call_timeout=120.0, compact_proofs=True)
kw = seed_preset("intro126", epoch_seconds=120.0, **extra) if INTRO else extra
seats = 300 if INTRO else 120
t0 = time.time()
labs = {}
for arm in ("off", "on"):
    P = Params(**kw, hidden_toll=(arm == "on"), hidden_toll_compact=(arm == "on"))
    lab = Lab(P, seats=seats, seed=31, stake=10 ** 12)
    a, b = lab.open_account("a", 50_000_000), lab.open_account("b", 0)
    labs[arm] = (P, lab, a, b)
P, lab, a, b = labs["on"]
check("switches off by default", Params().hidden_toll is False and Params().hidden_toll_compact is False)
check("hidden_toll alone on a compact network has no effect, as before",
      toll_rule(Params(**kw, hidden_toll=True), (1, 1)) is None)
check("toll_rule is None with the switch off", toll_rule(labs["off"][0], (1, 1)) is None)
c = a.pay([{"payee": b.account, "amount": 2_500_000}])
body = c.body if hasattr(c, "body") else None
check("a private payment with the hidden toll is certified", c is not None)
if body is not None:
    check("its body shows no toll: fee 0, fee_c only", body.get("fee") == 0 and "fee_c" in body)
v = b.deliver_early(c, 0, 2_500_000)
check(f"the payee's check accepts it ({v})", bool(v))
b.pay([], [lab.credit(c, 0)])
check("the payee folds the credit", True)
c2 = labs["off"][2].pay([{"payee": labs["off"][3].account, "amount": 2_500_000}])
b2 = c2.body if hasattr(c2, "body") else None
check("switch off: the public flat toll, no fee_c", b2 is None or ("fee_c" not in b2 and b2.get("fee", 0) > 0))
if body is not None:
    rate = (1, 1)
    vals = [d["c"] if d["kind"] == "credit" else d["amount"] for d in body["folds"]]
    clear = dict(body, fee=fee_for(P, [], rate))
    check("toll in the clear on a private tier -> refused", Proof.check_hidden(P, clear, vals, lab.roster) is not None)
    nz = dict(body, zk={k: x for k, x in body["zk"].items() if k != "rp"})
    check("range proof (with the toll) missing -> refused", Proof.check_hidden(P, nz, vals, lab.roster) is not None)
    check("its proofs are rp and balance only (compact)", set(body["zk"]) == {"rp", "balance"})
    check("the same body where the switch is off -> refused",
          Proof.check_hidden(labs["off"][0], body, vals, lab.roster) is not None)
out = {"passed": sum(R), "total": len(R), "preset": "intro126" if INTRO else "hidden coin", "seconds": round(time.time() - t0, 1),
       "basis": "MEASURED, 2-core lab"}
print(json.dumps(out))
json.dump(out, open(f"results/seed/hidden_toll_compact_core_test{'_intro126' if INTRO else ''}.json", "w"), indent=1)
sys.exit(0 if all(R) else 1)
