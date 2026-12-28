import json, os, sys, time
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R)
from ecash2.core import Lab, Params, Refused
from ecash2 import onepass

OUT, T0 = [], time.time()

def row(name, want, got, note=""):
    OUT.append({"case": name, "expected_today": want, "measured": got, "ok": want == got, "note": note})
    print(("PASS " if want == got else "FAIL ") + name, got, note)

def run(k, L=8, credit_life=False):
    P = Params(n=5, m=7, v=5, u=4)
    P.lifetime = L
    P.credit_life = credit_life
    lab = Lab(P, seats=30, seed=7)
    alice = lab.open_account("alice", 5_000_000)
    bob = lab.open_account("bob", 0)
    alice.pay([{"payee": bob.account, "amount": 1000}], [])
    assert alice.head["index"] >= 2
    ref = onepass.ref_of(alice.head)
    b0 = lab.roster.beacon_info[ref["beacon"]][0]
    lab.tick(k)
    V = onepass.View(P, lab.roster)
    now = lab.roster.current()
    end = b0 + P.lifetime + P.closing_window
    iss = onepass.issued(V, ref)
    cr = {"ref": ref, "dated": now}
    try:
        onepass.in_time(V, cr, ref["beacon"], now)
        it = True
    except Refused as e:
        it = "refused: %s" % e
    return now, end, iss, it

for k, name in [(0, "control, now"), (6, "inside the life"), (40, "far past the paying account's end")]:
    for cl in (False, True):
        now, end, iss, it = run(k, credit_life=cl)
        past = now > end
        tag = f"rule C {'on' if cl else 'off'}, {name}"
        row(tag + ": issued(spent head)", True, iss, f"now {now}, end {end}, past end {past}")
        want = True if not (cl and past) else "refused: credit dated past its paying account's end"
        row(tag + ": in_time(credit dated now)", want, it, "")
json.dump({"rows": OUT, "seconds": round(time.time() - T0, 1)}, open(os.path.join(R, "results", "onepass_life_probe.json"), "w"), indent=1)
print(sum(r["ok"] for r in OUT), "of", len(OUT), "as found")
