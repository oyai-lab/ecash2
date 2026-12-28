import json, os, sys, time
R0 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, R0)
from nacl.signing import SigningKey
from ecash2 import hidden, opening as op, zk

OUT, T0 = [], time.time()

def check(name, ok, detail=""):
    OUT.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)

def key(pq=False):
    sk = SigningKey.generate()
    sk64 = bytes(sk) + bytes(sk.verify_key)
    vk = bytes(sk.verify_key)
    return sk64, ((vk, hidden.kem_keys(sk64)[0]) if pq else vk)

def payment(n_out):

    outs, opens = [], []
    for k in range(n_out):
        v = 1000 + 7 * k
        C, r = zk.commit(v)
        acct, nonce = os.urandom(32).hex(), os.urandom(32)
        outs.append({"c": hidden.cx(C), "tag": hidden.payee_tag(acct, nonce)})
        opens.append({"v": v, "r": r.to_le_bytes().hex(), "acct": acct, "n": nonce.hex()})
    name = op.digest_body({"outs": outs})
    return name, outs, opens

def world(pq=False, n_out=2, t=2, n=3):
    hs = [key(pq) for _ in range(n)]
    holders = [op.Holder(i + 1, sk) for i, (sk, _) in enumerate(hs)]
    req_sk, req_vk = key()
    name, outs, opens = payment(n_out)
    rec = op.make_record(name, opens, [pk for _, pk in hs], t)
    return holders, (req_sk, req_vk), name, outs, opens, rec

def gives(holders, rec, log, seq):
    got, why = [], []
    for H in holders:
        s, w = H.release(rec, log, seq)
        (got if s else why).append(s or w)
    return got, why

def main():
    for pq in (False, True):
        tag = "hybrid" if pq else "x25519"
        holders, (req_sk, req_vk), name, outs, opens, rec = world(pq)
        log = op.Log()

        got, why = gives(holders, rec, log, 0)
        check(f"{tag}: no log entry, no share released", not got and len(why) == 3, why)

        seq = log.request(name, req_vk, b"basis-1")["seq"]
        got, why = gives(holders, rec, log, seq)
        check(f"{tag}: logged record, all three release", len(got) == 3, why)
        try:
            ops = op.open_record(rec, got[:2], req_sk, outs)
            check(f"{tag}: two shares open the record and it matches the payment", ops == opens)
        except op.OpenError as e:
            check(f"{tag}: two shares open the record and it matches the payment", False, e)
        rel = [r for r in log.rows if r["kind"] == "gave"]
        check(f"{tag}: each release is in the log after its request", len(rel) == 3 and all(r["ask"] == seq for r in rel)
              and log.verify())

        try:
            op.open_record(rec, got[:1], req_sk, outs)
            check(f"{tag}: one share alone does not open", False)
        except op.OpenError as e:
            check(f"{tag}: one share alone does not open", "fewer" in str(e), e)

    hs = [key() for _ in range(3)]
    pks = [pk for _, pk in hs]
    holders = [op.Holder(i + 1, sk) for i, (sk, _) in enumerate(hs)]
    req_sk, req_vk = key()
    nameA, outsA, opensA = payment(2)
    nameB, outsB, opensB = payment(2)
    recA, recB = op.make_record(nameA, opensA, pks, 2), op.make_record(nameB, opensB, pks, 2)
    log = op.Log()
    seqA = log.request(nameA, req_vk, b"basis-A")["seq"]
    got, why = gives(holders, recB, log, seqA)
    check("entry for record A does not release shares of record B", not got and len(why) == 3, why)

    spliced = dict(recB, name=recA["name"])
    got, why = gives(holders, spliced, log, seqA)
    check("record B's shares under record A's name are refused", not got and all("not for this record" in w for w in why), why)

    gotA, _ = gives(holders, recA, log, seqA)
    try:
        op.open_record(recB, gotA[:2], req_sk, outsB)
        check("shares of A do not open B", False)
    except op.OpenError as e:
        check("shares of A do not open B", True, e)

    sk1 = hs[0][0]
    one = {1: op.unpack_share(op.unseal_by(sk1, bytes.fromhex(recB["S"][0])))[2]}
    K1 = op.key_of(dict(recB, t=1), one)
    check("one rotten holder's share alone does not give K", zk.pt_bytes(zk.G * op._sc(K1)).hex() != recB["C"][0])

    two = dict(one); two[2] = op.unpack_share(op.unseal_by(hs[1][0], bytes.fromhex(recB["S"][1])))[2]
    K = op.key_of(recB, two)
    body = op._box(K, bytes.fromhex(recB["name"])).decrypt(bytes.fromhex(recB["E"]))
    check("LIMIT, as stated: two rotten holders of three open a record unlogged", op.unpack_opening(body[:op.OPEN_LEN]) == opensB[0])

    bad = dict(recA)
    bad["S"] = list(recA["S"])
    bad["S"][2] = op.seal_to(pks[2], op.pack_share(nameA, 3, 5)).hex()
    s, w = holders[2].release(bad, log, seqA)
    check("a share that does not match the commitments is not released", s is None and "commitments" in w, w)

    wrong = list(opensA); wrong[0] = dict(wrong[0], v=wrong[0]["v"] + 1)
    recW = op.make_record(nameA, wrong, pks, 2)
    got, _ = gives(holders, recW, log, seqA)
    try:
        op.open_record(recW, got[:2], req_sk, outsA)
        check("a record that does not match its payment is caught, payer at fault", False)
    except op.OpenError as e:
        check("a record that does not match its payment is caught, payer at fault", "payer at fault" in str(e), e)

    good, _ = gives(holders, recA, log, seqA)
    forged = op.seal_to(req_vk, op.pack_share(nameA, 2, 9)).hex()
    try:
        op.open_record(recA, [good[0], forged], req_sk, outsA)
        check("a holder that releases a bad share is named", False)
    except op.OpenError as e:
        check("a holder that releases a bad share is named", "holder 2" in str(e), e)

    log2 = op.Log(); log2.request(nameA, req_vk, b"x"); log2.request(nameB, req_vk, b"y")
    log2.rows[0]["name"] = nameB.hex()
    check("a changed log entry breaks the chain", not log2.verify())

    for pq in (False, True):
        ks = [key(pq) for _ in range(3)]
        nm, oo, opn = payment(3)
        rec = op.make_record(nm, opn, [pk for _, pk in ks], 2)
        b = op.to_bytes(rec)
        tag = "hybrid" if pq else "x25519"
        check(f"{tag}: binary record round-trips", op.from_bytes(b) == rec)
        bad_cut = []
        for cut in (b[:-1], b + b"\x00", b[:op.NAME + 2], b[:-150]):
            try:
                op.from_bytes(cut); bad_cut.append(len(cut))
            except op.OpenError:
                pass
        check(f"{tag}: cut or padded binary records refused", not bad_cut, bad_cut)
        hs2 = [op.Holder(i + 1, sk) for i, (sk, _) in enumerate(ks)]
        lg = op.Log(); sq = lg.request(nm, req_vk, b"bin")["seq"]
        got, _ = gives(hs2, op.from_bytes(b), lg, sq)
        try:
            check(f"{tag}: a record read back from binary opens", op.open_record(op.from_bytes(b), got[:2], req_sk, oo) == opn)
        except op.OpenError as e:
            check(f"{tag}: a record read back from binary opens", False, e)
    try:
        op.pack_opening(dict(opensA[0], v=2 ** 63)); check("an amount of 2**63 or more does not encode", False)
    except op.OpenError:
        check("an amount of 2**63 or more does not encode", True)
    try:
        op.unpack_share(nameA + b"\x01" + (op.R).to_bytes(32, "little")); check("a share not below the group order is refused", False)
    except op.OpenError:
        check("a share not below the group order is refused", True)
    ks = [key() for _ in range(3)]
    nm, _, opn = payment(1)
    rec = op.make_record(nm, opn, [pk for _, pk in ks], 2)
    lens = {len(bytes.fromhex(x)) for x in rec["S"]}
    check("an X25519 sealed share is 113 bytes", lens == {113}, lens)
    ksq = [key(True) for _ in range(3)]
    recq = op.make_record(nm, opn, [pk for _, pk in ksq], 2)
    lens = {len(bytes.fromhex(x)) for x in recq["S"]}
    check("a hybrid sealed share is 1,242 bytes", lens == {1242}, lens)

    ungated = [op.Holder(i + 1, sk, gate=False) for i, (sk, _) in enumerate(hs)]
    got, _ = gives(ungated, recB, op.Log(), 0)
    check("CONTROL gate off: shares released with no log entry (must break)", len(got) == 3)
    unbound = [op.Holder(i + 1, sk, bind_name=False) for i, (sk, _) in enumerate(hs)]
    got, why = gives(unbound, dict(recB, name=recA["name"], C=recB["C"]), log, seqA)
    check("CONTROL name binding off: B's shares released on A's entry (must break)", len(got) == 3, why)

    sizes = {}
    for pq in (False, True):
        for n_out in (1, 2, 4, 8):
            ks = [key(pq) for _ in range(3)]
            nm, _, opn = payment(n_out)
            rec = op.make_record(nm, opn, [pk for _, pk in ks], 2)
            sizes[f"{'hybrid' if pq else 'x25519'}_{n_out}out_2of3"] = op.record_bytes(rec)
    print("record sizes in bytes (MEASURED):", sizes)
    ok = all(o["pass"] for o in OUT)
    res = {"test": "opening_test", "pass": ok, "n": len(OUT), "passed": sum(o["pass"] for o in OUT),
           "seconds": round(time.time() - T0, 1), "record_bytes": sizes, "checks": OUT}
    os.makedirs(os.path.join(R0, "results"), exist_ok=True)
    with open(os.path.join(R0, "results", "opening_test.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(f"{res['passed']} of {res['n']} {'ALL PASS' if ok else 'FAILED'} in {res['seconds']} s")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
