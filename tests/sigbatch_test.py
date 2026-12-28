import json
import os
import random
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from nacl.signing import SigningKey, VerifyKey
from ecash2 import sigbatch as sb
from ecash2.core import accept_msg, sig_msg, sig_msg_t
from sigbatch_craft import B, L, TORS, T8, add, craft, enc, mul, q

N = [0, 0]

def ok(name, cond):
    N[0] += 1
    N[1] += bool(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name}")

def nacl_ok(k, m, s):
    try:
        VerifyKey(k).verify(m, s)
        return True
    except Exception:
        return False

rnd = random.Random(8)
keys = [SigningKey.generate() for _ in range(300)]

def honest(n, msg=None):
    out = []
    for i in range(n):
        k = rnd.choice(keys)
        bd = rnd.randbytes(32)
        m = [sig_msg(bd, "s1", i), sig_msg_t(bd, "s1", i, 10 ** 9, 4), accept_msg(bd)][i % 3]
        out.append((k.verify_key.encode(), m, k.sign(m).signature))
    return out

def broken(it, how):
    k, m, s = it
    return {"msg": (k, m + b"x", s), "R": (k, m, bytes([s[0] ^ 1]) + s[1:]), "s": (k, m, s[:40] + bytes([s[40] ^ 1]) + s[41:]),
            "key": (keys[0].verify_key.encode() if k != keys[0].verify_key.encode() else keys[1].verify_key.encode(), m, s),
            "s_plus_L": (k, m, s[:32] + (int.from_bytes(s[32:], "little") + L).to_bytes(32, "little")),
            "zero": (k, m, bytes(64)), "short": (k, m, s[:63]), "text": (k, m, s.hex()), "none": None,
            "key_short": (k[:31], m, s), "not_a_point": ((2).to_bytes(32, "little"), m, s)}[how]

HOW = ["msg", "R", "s", "key", "s_plus_L", "zero", "short", "text", "none", "key_short", "not_a_point"]

hs = honest(2000)
ok("2,000 honest signatures of three kinds hold together", sb.check_all(hs))
ok("and one by one", all(sb.check_each(hs)))
ok("and under today's library", all(nacl_ok(*h) for h in hs))
ok("nothing to check holds", sb.judge([]) == [] and sb.check_all([]))
ok("empty and long messages", sb.judge([(k.verify_key.encode(), m, k.sign(m).signature)
                                        for k, m in ((keys[0], b""), (keys[1], b"z" * 100_000), (keys[2], b""))]) == [True] * 3)

for h in HOW:
    its = honest(65)
    its[30] = broken(its[30], h)
    want = [i != 30 for i in range(65)]
    ok(f"one bad signature among 65 ({h}): it alone is refused", sb.judge(its) == want)
its = honest(2)
(k1, m1, s1), k = its[0], its[0][0]
sk = next(x for x in keys if x.verify_key.encode() == k)
m2 = b"second"
s2 = sk.sign(m2).signature
d = 12345
off = [(k, m1, s1[:32] + ((int.from_bytes(s1[32:], "little") + d) % L).to_bytes(32, "little")),
       (k, m2, s2[:32] + ((int.from_bytes(s2[32:], "little") - d) % L).to_bytes(32, "little"))]
ok("two false signatures whose errors cancel are both refused, 200 times over",
   all(sb.judge(off) == [False, False] and not sb.check_all(off) for _ in range(200)))

crafted = [craft(1000 + i * 8 + j, 77 + i, b"pay", TORS[i], TORS[j]) for i in range(8) for j in range(8)]
alone, batch = sb.check_each(crafted), [sb.check_all([c]) for c in crafted]
ok("64 signatures crafted with small-order points: alone and in a batch agree", alone == batch)
ok("the same among honest ones", all(sb.check_all(honest(5) + [c]) == a for c, a in zip(crafted, alone)))
today = [nacl_ok(*c) for c in crafted]
ok(f"today's library does not agree: it refuses {sum(a and not t for a, t in zip(alone, today))} of the {sum(alone)} "
   "this rule accepts, so no place may keep it", any(a and not t for a, t in zip(alone, today)))
ok("it accepts none that this rule refuses", not any(t and not a for a, t in zip(alone, today)))

ok("every honest key is sound", all(sb.key_ok(k.verify_key.encode()) for k in keys))
ok("no key of small order is", not any(sb.key_ok(enc(t)) for t in TORS))
ok("no honest key with a small-order point added is", not any(sb.key_ok(enc(add(mul(B, 99), t))) for t in TORS[1:]))
ok("no second encoding of a point is", not any(sb.key_ok(b) for b in (
    (q + 1).to_bytes(32, "little"), (q + 1 | 1 << 255).to_bytes(32, "little"), (1 | 1 << 255).to_bytes(32, "little"))))
ok("nor wrong lengths, types or points", not any(sb.key_ok(b) for b in (b"", bytes(31), bytes(33), "00" * 32, None,
                                                                        (2).to_bytes(32, "little"), b"\xff" * 32)))
R = mul(B, 5)
deny = [(enc(T8), m, enc(R) + (5).to_bytes(32, "little")) for m in (b"pay 5 to alice", b"pay 9 to bob")]
ok("why it matters: a small-order key makes one signature stand for two messages; key_ok refuses that key",
   sb.judge(deny) == [True, True] and not sb.key_ok(enc(T8)))

b = sb.SigBatcher()
ok("a request gets its own answers", b.verify(honest(65)) == [True] * 65 and b.verify([]) == [])
reqs = [honest(rnd.choice([52, 136, 169, 219])) for _ in range(48)]
bad = {5: "msg", 17: "zero", 40: "none"}
for i, h in bad.items():
    reqs[i][9] = broken(reqs[i][9], h)

def together(b, reqs):
    out, gate = [None] * len(reqs), threading.Barrier(len(reqs))

    def go(i):
        gate.wait()
        try:
            out[i] = b.verify(reqs[i])
        except Exception as e:
            out[i] = e
    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(reqs))]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    return out

out = together(b, reqs)
ok("48 requests at once, three with a bad signature: only those three signatures are refused",
   all(out[i] == [not (i in bad and j == 9) for j in range(len(reqs[i]))] for i in range(48)))
ok(f"and they were joined ({b.batches} batches, the largest {b.largest})", b.batches < 48 and b.largest > 219)
b = sb.SigBatcher(most=200)
out = together(b, reqs)
ok("a small limit: the same answers, no request cut or lost",
   all(out[i] == [not (i in bad and j == 9) for j in range(len(reqs[i]))] for i in range(48)) and b.largest <= 219)
real, calls = sb.check_all, [0]

def fails_once(items):
    calls[0] += 1
    if calls[0] == 2:
        raise RuntimeError("made to fail")
    return real(items)

sb.check_all = fails_once
b = sb.SigBatcher()
out = together(b, [honest(100) for _ in range(12)])
sb.check_all = real
ok("a caller that fails in the middle of a batch fails alone; the others get their answers",
   sum(isinstance(o, Exception) for o in out) == 1 and sum(o == [True] * 100 for o in out) == 11 and not b.busy)
for bad_most in (0, -1, 1.5, True, None):
    try:
        sb.SigBatcher(bad_most)
        ok(f"limit {bad_most} refused", False)
    except ValueError:
        ok(f"limit {bad_most} refused", True)

cost = {}
for n, rounds in ((65, 40), (169, 30), (2704, 8)):
    its, v = honest(n), []
    for _ in range(rounds):
        t = time.thread_time()
        assert sb.check_all(its)
        v.append(time.thread_time() - t)
    cost[f"batch_{n}_us_each"] = round(sorted(v)[rounds // 2] / n * 1e6, 1)
its, v, w = honest(400), [], []
for _ in range(9):
    t = time.thread_time()
    sb.check_each(its)
    v.append(time.thread_time() - t)
    t = time.thread_time()
    all(nacl_ok(*i) for i in its)
    w.append(time.thread_time() - t)
cost["alone_us"], cost["pynacl_us"] = round(sorted(v)[4] / 400 * 1e6, 1), round(sorted(w)[4] / 400 * 1e6, 1)
print("cost, MEASURED, shared container:", cost)
print(f"{N[1]} of {N[0]} PASS")
json.dump({"passed": N[1], "of": N[0], "cost_us": cost, "what": "tests/sigbatch_test.py, MEASURED, thread processor "
           "time, shared 2-core container with the attack pass running. Only 300 keys here, which flatters the large batch; results/sigbench.json draws from 5,000 seats"},
          open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "sigbatch_test.json"), "w"), indent=1)
sys.exit(N[0] != N[1])
