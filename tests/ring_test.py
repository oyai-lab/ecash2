import copy, json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2 import hidden as hd, ring as rg, zk
from ecash2.core import Params

OUT, T0 = [], time.time()
BN = hd.BANKNOTE
Z = hd.Opening(0, zk.ZERO)

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}   {detail}", flush=True)

class Party:
    def __init__(self, name):
        self.sk = SigningKey.generate()
        self.vk = bytes(self.sk.verify_key)
        self.acct = hd.h("account-owner", self.vk).hex()
        self.name = name

    def sk64(self):
        return bytes(self.sk._signing_key)

def funded(p, dollars):

    g = {"account": p.acct, "beacon": os.urandom(16).hex(), "epoch": 1, "index": 0, "balance_c": hd.ZERO_C,
         "fee_credit_c": hd.ZERO_C, "genesis": True}
    b, pr, bal, fc, _ = hd.make_payment(BN, g, Z, Z, [], [("open-" + p.name, dollars + BN.open_fee + BN.toll)], [])
    assert hd.check(b, pr) is None
    return b["new_head"], bal, fc

def build(parties, state, amounts, deadline=100):

    k = len(parties)
    wires, opens = [], []
    for i, p in enumerate(parties):
        q = parties[(i + 1) % k]
        pw, op = rg.post_pending(BN, state[i][0], [(q.vk, q.acct, amounts[i])], deadline)
        wires.append(pw)
        opens.append(op)
    links = []
    for i in range(k):
        dst = (i + 1) % k
        _, _, nonce = hd.unseal(parties[dst].sk64(), parties[dst].acct, wires[i]["outputs"][0])
        links.append([[i, 0], dst, nonce.hex()])
    ring = {"wires": wires, "links": links}
    bodies, proofs, news = [], [], []
    for i, p in enumerate(parties):
        h, bal, fc = state[i]
        b, pr, nb, nf, _ = rg.ring_body(BN, ring, i, h, bal, fc, opens[i], p.sk64())
        bodies.append(b)
        proofs.append(pr)
        news.append((nb, nf))
    ring["auth"] = [rg.authorize(p.sk, b) for p, b in zip(parties, bodies)]
    return ring, bodies, proofs, opens, news

def main():
    ON = Params()
    ON.ring_settle = True
    ON.ring_hidden = True
    alice, bob, carol = Party("alice"), Party("bob"), Party("carol")
    ps = [alice, bob, carol]
    state = [funded(p, 10_000_000) for p in ps]
    amounts = [500_000_000, 500_000_000, 500_000_000]

    for i, p in enumerate(ps):
        q = ps[(i + 1) % 3]
        try:
            hd.make_payment(BN, state[i][0], state[i][1], state[i][2], [], [], [(q.vk, q.acct, amounts[i])])
            check(f"{p.name} cannot pay $500 alone", False)
        except zk.ZkError:
            check(f"{p.name} cannot pay $500 alone", True)

    t0 = time.time()
    ring, bodies, proofs, opens, news = build(ps, state, amounts)
    t_build = time.time() - t0
    check("switch off: the ring is refused", rg.check_ring(Params(), ring, bodies, proofs, 50) == "ring settlement is off")
    OPEN = Params()
    OPEN.ring_settle = True
    why = rg.check_ring(OPEN, ring, bodies, proofs, 50)
    check("rule: under the open default a hidden ring is refused", why is not None and "form" in why, why)
    t0 = time.time()
    why = rg.check_ring(ON, ring, bodies, proofs, 50)
    t_check = time.time() - t0
    check("a pure ring of three $500 wires, $10 each on hand, settles", why is None, why)
    check("each new balance is exactly the old one (net zero; the toll comes from the fee credit)",
          all(nb.v == state[i][1].v for i, (nb, _) in enumerate(news)), [nb.v for nb, _ in news])
    check("no ring body shows an amount in the open",
          all("amount" not in json.dumps(b["outputs"]) and not any(d.get("kind") == "wire" for d in b["folds"])
              for b in bodies))

    try:
        build(ps, state, [520_000_000, 500_000_000, 500_000_000])
        check("a payer whose net is below zero cannot make its ring body", False)
    except zk.ZkError:
        check("a payer whose net is below zero cannot make its ring body", True)

    k = 3
    w2, o2 = [], []
    for i, p in enumerate(ps):
        q = ps[(i + 1) % k]
        pw, op = rg.post_pending(BN, state[i][0], [(q.vk, q.acct, [520_000_000, 500_000_000, 500_000_000][i])], 100)
        w2.append(pw), o2.append(op)
    L2 = []
    for i in range(k):
        dst = (i + 1) % k
        _, _, n = hd.unseal(ps[dst].sk64(), ps[dst].acct, w2[i]["outputs"][0])
        L2.append([[i, 0], dst, n.hex()])
    r2 = {"wires": w2, "links": L2}
    B2, P2 = [], []
    for i, p in enumerate(ps):
        h, bal, fc = state[i]
        kw = {"new_bal_value": 0} if i == 0 else {}
        try:
            b, pr, *_ = rg.ring_body(BN, r2, i, h, bal, fc, o2[i], p.sk64(), **kw)
        except zk.ZkError as e:
            b, pr = None, None
            check("forged net: proof cannot be made", True, e)
        B2.append(b), P2.append(pr)
    if all(B2):
        r2["auth"] = [rg.authorize(p.sk, b) for p, b in zip(ps, B2)]
        why = rg.check_ring(ON, r2, B2, P2, 50)
        check("a forged net position (balance claimed 0, truly -$10) is refused", why is not None, why)

    def refused(name, mutate, now=50, tag=None):
        r, b, p = copy.deepcopy(ring), copy.deepcopy(bodies), copy.deepcopy(proofs)
        mutate(r, b, p)
        why = rg.check_ring(ON, r, b, p, now)
        check(name, why is not None and (tag is None or tag in why), why)

    refused("K5: past a wire's deadline", lambda r, b, p: None, now=101, tag="deadline")
    refused("K1: a body spends another slot", lambda r, b, p: r["wires"][1].__setitem__("index", 7), tag="slot")
    refused("K1: a body's outputs differ from the posted ones",
            lambda r, b, p: b[0]["outputs"].__setitem__(0, dict(b[0]["outputs"][0], c=b[1]["outputs"][0]["c"])),
            tag="outputs")
    refused("K1: an account twice", lambda r, b, p: r["wires"][2].__setitem__("account", r["wires"][0]["account"]),
            tag="twice")
    refused("K3: an output linked twice", lambda r, b, p: r["links"].append(copy.deepcopy(r["links"][0])),
            tag="linked twice")
    refused("K3: a link dropped (its credit would vanish)", lambda r, b, p: r["links"].pop(0), tag="folds")
    refused("K3: a link to itself", lambda r, b, p: r["links"][0].__setitem__(1, 0), tag="itself")
    refused("K2: a link to the wrong payee", lambda r, b, p: r["links"][0].__setitem__(1, 2), tag="payee")
    refused("K2: a fold with another commitment",
            lambda r, b, p: b[1]["folds"][0].__setitem__("c", b[2]["outputs"][0]["c"]), tag="folds")
    refused("K2: an extra fold not of the ring",
            lambda r, b, p: b[1]["folds"].append({"kind": "credit", "nul": "00" * 32, "c": b[2]["outputs"][0]["c"]}),
            tag="folds")
    refused("K2: a wire fold slipped in",
            lambda r, b, p: b[1]["folds"].append({"kind": "wire", "nul": "w", "amount": 5}), tag="not a ring credit")
    refused("K4: a body's proofs swapped with another's", lambda r, b, p: p.__setitem__(0, p[1]), tag="refused")
    refused("K4: a body whose balance proof is cut", lambda r, b, p: p[2].pop("balance"), tag="refused")
    refused("K6: no owner authorizations", lambda r, b, p: r.pop("auth"), tag="K6")
    refused("K6: an authorization by another account's owner",
            lambda r, b, p: r["auth"].__setitem__(0, r["auth"][1]), tag="K6")
    refused("one wire only", lambda r, b, p: (r["wires"].__delitem__(slice(1, None)), b.__delitem__(slice(1, None)),
                                            p.__delitem__(slice(1, None)), r["links"].clear()), tag="two wires")

    d = rg.ring_digest(ring, bodies)
    s = rg.SlotSigner()
    slot = (ring["wires"][0]["account"], ring["wires"][0]["index"])
    check("slot: an honest seat signs the ring", s.sign(slot, d))
    check("slot: the same ring again is fine", s.sign(slot, d))
    check("slot: then not the lapse", not s.sign(slot, rg.lapse_digest(ring["wires"][0])))
    s2 = rg.SlotSigner()
    check("slot: a seat that signed the lapse", s2.sign(slot, rg.lapse_digest(ring["wires"][0])))
    check("slot: then not the ring", not s2.sign(slot, d))
    other = copy.deepcopy(bodies)
    other[2] = bodies[2]
    r3 = copy.deepcopy(ring)
    r3["links"] = list(reversed(r3["links"]))
    check("slot: a ring that differs in any way is another body", rg.ring_digest(r3, other) != d)

    check("timing", True, f"build 3 bodies {t_build:.2f} s, check the ring {t_check:.2f} s")
    npass = sum(r["pass"] for r in OUT)
    print(f"\n{npass} of {len(OUT)} pass, {time.time() - T0:.0f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    json.dump({"pass": npass, "of": len(OUT), "checks": OUT, "build_s": t_build, "check_s": t_check},
              open(os.path.join(R0, "results", "ring_test.json"), "w"), indent=1)
    return npass == len(OUT)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
