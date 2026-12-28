import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2 import core, hidden, opening as op, optin as oi, zk

OUT, T0, MEAS = [], time.time(), {}

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)

def sk64(sk):
    return bytes(sk) + bytes(sk.verify_key)

class Holders:
    def __init__(self, n):
        self.sks = [SigningKey.generate() for _ in range(n)]
        self.vks = [bytes(s.verify_key) for s in self.sks]
        self.H = [op.Holder(i + 1, sk64(s)) for i, s in enumerate(self.sks)]

def owner():
    sk = SigningKey.generate()
    return sk, core.account_of(bytes(sk.verify_key))

def signed(policy, osk, hs, which):
    return {"policy": policy, "owner": oi.owner_sign(policy, osk),
            "holders": [oi.holder_sign(policy, i, hs.sks[i - 1]) for i in which]}

def payment(acct, index, n_out=2):
    outs, opens = [], []
    for k in range(n_out):
        v = 1000 + 37 * k + index
        C, r = zk.commit(v)
        pacct, nonce = os.urandom(32).hex(), os.urandom(32)
        outs.append({"c": hidden.cx(C), "tag": hidden.payee_tag(pacct, nonce)})
        opens.append({"v": v, "r": r.to_le_bytes().hex(), "acct": pacct, "n": nonce.hex()})
    body = {"old_head": {"account": acct, "index": index}, "outputs": outs, "salt": os.urandom(8).hex()}
    return body, outs, opens

def released(hs, rec, log, seq, idx):
    got = []
    for i in idx:
        s, w = hs.H[i - 1].release(rec, log, seq)
        got.append(s) if s else None
    return got

def main():
    hs = Holders(3)
    osk, acct = owner()
    R = oi.Registry()

    check("an account is private until its owner opts in (no policy at any index)",
          all(R.policy_at(acct, i) is None for i in range(0, 50)))

    p = oi.make_policy(acct, hs.vks, 2, from_index=5)
    check("a stranger's signature does not opt an account in",
          R.accept({"policy": p, "owner": oi.owner_sign(p, SigningKey.generate()),
                    "holders": [oi.holder_sign(p, i, hs.sks[i - 1]) for i in (1, 2)]}, 4)
          == "not signed by the account's owner")
    pay_sig = {"vk": bytes(osk.verify_key).hex(),
               "sig": osk.sign(core.owner_msg(core.body_digest(payment(acct, 4)[0]))).signature.hex()}
    check("the owner's payment signature is not an opt-in (own tag)",
          R.accept({"policy": p, "owner": pay_sig, "holders": signed(p, osk, hs, (1, 2))["holders"]}, 4)
          == "owner signature does not verify")
    check("the holders alone cannot opt an account in (no owner signature)",
          R.accept({"policy": p, "owner": {}, "holders": signed(p, osk, hs, (1, 2, 3))["holders"]}, 4) is not None)
    o_ok = signed(p, osk, hs, (1, 2))
    for field, val in (("t", 3), ("holders", hs.vks[:2] + [bytes(32)]), ("rules", {"escrow": True}),
                       ("from_index", 6), ("until_epoch", 9)):
        q = dict(p, **{field: [h.hex() if isinstance(h, bytes) else h for h in val] if field == "holders" else val})
        check(f"a policy changed after signing ({field}) is refused",
              R.accept(dict(o_ok, policy=q), 4) is not None)
    q = dict(p, t=1)
    check("a quorum of one is refused (no single holder opens a record)",
          R.accept(signed(q, osk, hs, (1, 2)), 4) == "quorum must be at least 2 and at most the number of holders")
    q = dict(p, holders=[hs.vks[0].hex()] * 3)
    check("holders must be distinct", R.accept(signed(q, osk, hs, (1, 2)), 4) == "holders not distinct")
    q = dict(p, rules={"report_everything": True})
    check("an unknown rule is refused, not ignored", R.accept(signed(q, osk, hs, (1, 2)), 4) == "unknown rule")
    check("fewer holders than the quorum agreeing is refused",
          R.accept(signed(p, osk, hs, (1,)), 4) == "fewer holders agreed than the quorum")
    bad = signed(p, osk, hs, (1, 2))
    bad["holders"][1] = {"i": 2, "sig": hs.sks[2].sign(oi.holder_msg(p)).signature.hex()}
    check("a holder signature under another holder's index is refused",
          R.accept(bad, 4) == "a holder signature does not verify")
    check("an opt-in cannot reach back to the current head or earlier",
          R.accept(signed(dict(p, from_index=4), osk, hs, (1, 2)), 4)
          == "an opt-in reaches only heads after the current one")
    t0 = time.perf_counter()
    why = R.accept(o_ok, 4)
    MEAS["accept_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    check("the owner's signed opt-in with a quorum of holders agreeing is accepted", why is None, why)
    check("the policy covers heads from from_index on, and none before",
          R.policy_at(acct, 5) == p and R.policy_at(acct, 4) is None and R.policy_at(acct, 99) == p)
    osk2, acct2 = owner()
    check("another account stays private", R.policy_at(acct2, 7) is None)
    check("a second policy while one is live is refused",
          R.accept(signed(oi.make_policy(acct, hs.vks, 3, 9), osk, hs, (1, 2, 3)), 6)
          == "the account is already under a policy")

    stranger = SigningKey.generate()
    pd = oi.policy_digest(p)
    check("a stranger cannot withdraw the owner's policy",
          R.withdraw(acct, 20, {"vk": bytes(stranger.verify_key).hex(),
                                "sig": stranger.sign(oi.withdraw_msg(acct, pd, 20)).signature.hex()}, 12) is not None)
    wsig = {"vk": bytes(osk.verify_key).hex(), "sig": osk.sign(oi.withdraw_msg(acct, pd, 20)).signature.hex()}
    check("a withdrawal cannot reach back", R.withdraw(acct, 12, wsig, 12) is not None)
    check("the owner withdraws, from a later head", R.withdraw(acct, 20, wsig, 12) is None)
    check("after withdrawal: heads 5..19 stay under the policy, 20 on are private",
          R.policy_at(acct, 19) == p and R.policy_at(acct, 20) is None and R.policy_at(acct, 4) is None)
    check("a replayed opt-in is refused", R.accept(o_ok, 25) == "this opt-in was already used")
    pn = oi.make_policy(acct2, hs.vks, 2, 1, withdraw=False, until_epoch=100)
    check("opt-in with no withdrawal and a term", R.accept(signed(pn, osk2, hs, (2, 3)), 0) is None)
    w2 = {"vk": bytes(osk2.verify_key).hex(),
          "sig": osk2.sign(oi.withdraw_msg(acct2, oi.policy_digest(pn), 5)).signature.hex()}
    check("a policy that allows no withdrawal cannot be withdrawn",
          R.withdraw(acct2, 5, w2, 1) == "this policy does not allow withdrawal")
    check("the term ends the policy", R.policy_at(acct2, 3, 100) == pn and R.policy_at(acct2, 3, 101) is None)

    osk3, acct3 = owner()
    reg_sk = SigningKey.generate()
    p3 = oi.make_policy(acct3, hs.vks, 2, 1, rules={"register": bytes(reg_sk.verify_key).hex(),
                                                    "cap": {"amount": 5000, "window": 10}, "escrow": True})
    check("a policy with all three rules, signed by owner and quorum", R.accept(signed(p3, osk3, hs, (1, 3)), 0) is None)
    store = oi.RecordStore()
    pays = [payment(acct3, i) for i in range(1, 6)]
    seal_ms = []
    for k, (body, outs, opens) in enumerate(pays):
        if k == 2:
            continue
        t0 = time.perf_counter()
        s = oi.seal_payment(p3, core.body_digest(body), opens)
        seal_ms.append((time.perf_counter() - t0) * 1000)
        if k == 3:
            s.pop("reg")
        store.put(s)
    MEAS["seal_payment_ms_mean"] = round(sum(seal_ms) / len(seal_ms), 2)
    MEAS["record_bytes_2out_2of3"] = op.record_bytes(store.get(core.body_digest(pays[0][0]))["rec"])
    other, _, _ = payment(acct, 3)
    priv = payment(acct, 25)[0]
    found = oi.audit(R, [b for b, _, _ in pays] + [other, priv], store)
    got = {(a, i): w for _, a, i, w in found}
    check("the audit finds the payment with no record", got.get((acct3, 3)) == "no record", found)
    check("the audit finds the payment with no registration", got.get((acct3, 4)) == "no registration", found)
    check("the audit flags nothing else, and never looks at a private account's payments", len(found) == 2, found)
    wrong = oi.seal_payment(p3, core.body_digest(pays[0][0]), pays[0][2])
    wrong["name"] = core.body_digest(pays[2][0]).hex()
    check("a record for another payment does not fit",
          oi.record_fits(p3, wrong["rec"], core.body_digest(pays[2][0]), 2) == "record names another payment")
    p_lo = dict(p3, t=3)
    check("a record sealed to a smaller quorum than the policy's does not fit",
          oi.record_fits(p_lo, store.get(core.body_digest(pays[0][0]))["rec"], core.body_digest(pays[0][0]), 2)
          == "record is not sealed to this policy's quorum")
    rec0 = store.get(core.body_digest(pays[0][0]))["rec"]
    check("each holder checks its own share without releasing it",
          all(oi.holder_check(rec0, i, sk64(hs.sks[i - 1])) for i in (1, 2, 3))
          and not oi.holder_check(rec0, 1, sk64(hs.sks[1])))

    log = op.Log()
    rq_sk = SigningKey.generate()
    rq64, rq_vk = sk64(rq_sk), bytes(rq_sk.verify_key)
    seq = log.request(core.body_digest(pays[0][0]), rq_vk, b"court order 1")["seq"]
    one = released(hs, rec0, log, seq, (1,))
    try:
        op.open_record(rec0, one, rq64, pays[0][1])
        check("one holder's share opens nothing", False)
    except op.OpenError as e:
        check("one holder's share opens nothing", "fewer shares" in str(e), e)
    two = released(hs, rec0, log, seq, (1, 2))
    ops = op.open_record(rec0, two, rq64, pays[0][1])
    check("a quorum opens the one record asked for, checked against the payment",
          [o["v"] for o in ops] == [o["v"] for o in pays[0][2]])
    rec1 = store.get(core.body_digest(pays[1][0]))["rec"]
    s_other = [hs.H[0].release(rec1, log, seq), hs.H[1].release(rec1, log, seq)]
    check("the same request opens no other record (holders refuse)", all(s is None for s, _ in s_other), s_other)
    check("every release is on the log", sum(r["kind"] == "gave" for r in log.rows) == 3 and log.verify())
    regH = op.Holder(1, sk64(reg_sk))
    rreg = store.get(core.body_digest(pays[1][0]))["reg"]
    seq2 = log.request(core.body_digest(pays[1][0]), rq_vk, b"bank inquiry")["seq"]
    sreg, _ = regH.release(rreg, log, seq2)
    check("rule register: the named registrar opens the registered record alone",
          [o["v"] for o in op.open_record(rreg, [sreg], rq64, pays[1][1])] == [o["v"] for o in pays[1][2]])

    erec = oi.seal_escrow(p3, bytes(osk3))
    seq3 = log.request(oi.escrow_name(p3), rq_vk, b"escrow order")["seq"]
    seed = oi.escrow_open(p3, erec, released(hs, erec, log, seq3, (2, 3)), rq64)
    check("rule escrow: a quorum recovers the owner's key, and only upon a logged request",
          seed == bytes(osk3) and hs.H[0].release(erec, log, seq)[0] is None)
    try:
        oi.escrow_open(p3, erec, released(hs, erec, log, seq3, (2,)), rq64)
        check("rule escrow: one holder cannot recover the key", False)
    except op.OpenError:
        check("rule escrow: one holder cannot recover the key", True)
    fake = oi.seal_escrow(p3, bytes(SigningKey.generate()))
    seq4 = log.request(oi.escrow_name(p3), rq_vk, b"escrow order 2")["seq"]
    try:
        oi.escrow_open(p3, fake, released(hs, fake, log, seq4, (1, 2)), rq64)
        check("an escrowed key that is not the account's is caught, owner at fault", False)
    except oi.OptInError as e:
        check("an escrowed key that is not the account's is caught, owner at fault", "owner at fault" in str(e), e)

    paid = [(1, 2000), (5, 2000)]
    check("rule cap, kept by the owner's wallet: within the cap over the window",
          oi.cap_ok(p3, paid, 9, 1000) and not oi.cap_ok(p3, paid, 9, 1001) and oi.cap_ok(p3, paid, 11, 3000))
    check("no cap rule, no limit", oi.cap_ok(p, paid, 9, 10 ** 12))

    me = SigningKey.generate()
    comb = oi.Combiner(sk64(hs.sks[0]))
    flog = op.Log()
    items = []
    for body, outs, opens in pays[:2]:
        rec = store.get(core.body_digest(body))["rec"]
        sq = flog.request(core.body_digest(body), comb.vk, b"is the total at most 5000?")["seq"]
        items.append((sq, rec, released(hs, rec, flog, sq, (2, 3)), outs))
    outs_all = pays[0][1] + pays[1][1]
    total = sum(o["v"] for o in pays[0][2] + pays[1][2])
    t0 = time.perf_counter()
    prf = comb.answer_at_most(flog, items, 5000)
    MEAS["fact_answer_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    ctx = oi.fact_ctx([flog.ask(s) for s, *_ in items], 5000)
    t0 = time.perf_counter()
    ok = oi.check_at_most(ctx, outs_all, 5000, prf)
    MEAS["fact_check_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    MEAS["fact_proof_bytes"] = len(prf)
    check("a question answered with the fact alone: the requester checks it from public commitments", ok)
    check("the proof shows no amount: same size whatever the amounts", len(prf) == zk.range_size(63))
    check("the proof does not hold for a smaller limit", not oi.check_at_most(ctx, outs_all, total - 1, prf))
    check("the proof does not hold for other payments", not oi.check_at_most(ctx, pays[2][1] + pays[1][1], 5000, prf))
    check("the proof does not hold under another request",
          not oi.check_at_most(oi.fact_ctx([flog.ask(items[0][0])], 5000), outs_all, 5000, prf))
    try:
        comb.answer_at_most(flog, items, total - 1)
        check("no proof of a false fact", False)
    except oi.OptInError:
        check("no proof of a false fact", True)
    try:
        oi.Combiner(sk64(me)).answer_at_most(flog, items, 5000)
        check("only the combiner the log names can answer", False)
    except (oi.OptInError, op.OpenError):
        check("only the combiner the log names can answer", True)

    src = {m: open(os.path.join(R0, "ecash2", m + ".py")).read() for m in
           ("core", "onepass", "compact", "strike", "ring", "hidden", "zk", "sigbatch", "guyfawkes", "gf_stage1")}
    imp = __import__("re").compile(r"import[^\n#]*\boptin\b")

    def _allowed_core(text):
        import ast
        tree, ok = ast.parse(text), set()
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name in ("Lab", "Wallet")]:
            for f in cls.body:
                if isinstance(f, ast.FunctionDef) and (cls.name, f.name) in (("Lab", "__init__"), ("Lab", "opt_in"),
                                                                              ("Wallet", "advance")):
                    ok |= set(range(f.lineno, f.end_lineno + 1))
        lines = text.split("\n")
        return all(i + 1 in ok for i, ln in enumerate(lines) if imp.search(ln))
    bad = [m for m, s in src.items() if imp.search(s) and not (m == "core" and _allowed_core(s))]
    check("no payment-path module imports optin (no added latency)", not bad, bad)

    keep = core.owner_sig_ok
    core.owner_sig_ok = lambda a, m, acc: None
    try:
        Rc = oi.Registry()
        o5, a5 = owner()
        p5 = oi.make_policy(a5, hs.vks, 2, 1)
        broke = Rc.accept({"policy": p5, "owner": oi.owner_sign(p5, SigningKey.generate()),
                           "holders": signed(p5, o5, hs, (1, 2))["holders"]}, 0) is None
    finally:
        core.owner_sig_ok = keep
    check("CONTROL owner check off: a stranger opts the account in (must break)", broke)
    keep = oi.policy_shape_why
    oi.policy_shape_why = lambda q: None
    try:
        Rc = oi.Registry()
        o6, a6 = owner()
        p6 = dict(oi.make_policy(a6, hs.vks, 2, 1), t=1)
        broke = Rc.accept(signed(p6, o6, hs, (1,)), 0) is None
    finally:
        oi.policy_shape_why = keep
    check("CONTROL shape check off: a quorum of one is accepted (must break)", broke)

    n_ok = sum(o["pass"] for o in OUT)
    print("MEASURED:", MEAS)
    print(f"{n_ok} of {len(OUT)} {'ALL PASS' if n_ok == len(OUT) else 'FAILURES'} in {time.time() - T0:.1f} s")
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "optin_test.json"), "w") as f:
        json.dump({"checks": OUT, "measured": MEAS, "pass": n_ok, "total": len(OUT)}, f, indent=1)
    return 0 if n_ok == len(OUT) else 1

if __name__ == "__main__":
    sys.exit(main())
