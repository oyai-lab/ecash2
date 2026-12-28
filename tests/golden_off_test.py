import hashlib
import json
import os
import random
import sys
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

_SITE = {}
_real_urandom = os.urandom

def _det_urandom(n):
    f = traceback.extract_stack(limit=3)[0]
    key = (os.path.basename(f.filename), f.name)
    k = _SITE.get(key, 0)
    _SITE[key] = k + 1
    out, i = b"", 0
    while len(out) < n:
        out += hashlib.sha256(f"golden|{key[0]}|{key[1]}|{k}|{i}".encode()).digest()
        i += 1
    return out[:n]

os.urandom = _det_urandom
import nacl.signing

_gen = {"k": 0}

def _det_generate(cls):
    _gen["k"] += 1
    return cls(hashlib.sha256(f"golden|ed25519|{_gen['k']}".encode()).digest())

nacl.signing.SigningKey.generate = classmethod(_det_generate)
random.seed(1171)

from ecash2 import core
from ecash2.core import Lab, Params, ser, head_seed, verifier_places

OLD = os.environ.get("GOLDEN_OLD", "b458bae")
REF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", f"golden_off_{OLD}.json")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "golden_off_test.json")

def seed_of(P, head, roster):
    import inspect
    if len(inspect.signature(head_seed).parameters) >= 3:
        return head_seed(P, head, roster)
    return head_seed(P, head)

def h(b):
    return hashlib.sha256(b if isinstance(b, bytes) else str(b).encode()).hexdigest()

def places(P, roster, head):
    sp = getattr(core, "signer_places", None) or getattr(core, "places", None)
    out = {"verifier": list(verifier_places(P, roster, head))}
    try:
        out["signer"] = list(sp(P, roster, head)) if sp else None
    except Exception as x:
        out["signer"] = f"n/a: {type(x).__name__}"
    return out

def scenario():
    ctl = os.environ.get("GOLDEN_CONTROL", "")
    P = Params(n=31, m=35, v=20, u=16, **({ctl: True} if ctl else {}))
    lab = Lab(P, seats=120, seed=7)
    a, b = lab.open_account("a", 5_000_000), lab.open_account("b", 0)
    rec = {"roster_digest_0": h(lab.roster.digest(lab.roster.current()))}
    steps = []
    for i in range(3):
        head = dict(a.head)
        steps.append({"head_seed": seed_of(P, head, lab.roster).hex(), **places(P, lab.roster, head)})
        c = a.pay([{"payee": b.account, "amount": 1000 + i}])
        steps[-1].update(cert_bytes=h(ser(c)), cert_digest=h(c.digest()))
    f = b.claimed(lab.credit(c, 0))
    fa = b.approvals(f, b.bind([], [f]))
    head = dict(b.head)
    st = {"head_seed": seed_of(P, head, lab.roster).hex(), **places(P, lab.roster, head)}
    c2 = b.acceptance(b.collect(b.build([], [fa])))
    st.update(cert_bytes=h(ser(c2)), cert_digest=h(c2.digest()))
    steps.append(st)
    rec["steps"] = steps
    rec["roster_digest_end"] = h(lab.roster.digest(lab.roster.current()))
    return rec

def main():
    rec = scenario()
    again = None
    if len(sys.argv) > 1 and sys.argv[1] == "record":
        with open(REF, "w") as f:
            json.dump(rec, f, indent=1)
        print(f"recorded {REF}")
        return 0
    with open(REF) as f:
        ref = json.load(f)
    res, bad = [], 0

    def walk(p, x, y):
        nonlocal bad
        if isinstance(x, dict) and isinstance(y, dict):
            for k in sorted(set(x) | set(y)):
                walk(f"{p}.{k}", x.get(k), y.get(k))
        elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y) and any(isinstance(e, dict) for e in x):
            for i, (u, v) in enumerate(zip(x, y)):
                walk(f"{p}[{i}]", u, v)
        else:
            ok = x == y
            bad += not ok
            res.append({"check": p, "pass": ok})
            print(("PASS " if ok else "FAIL ") + p, flush=True)
    walk("golden", ref, rec)
    with open(OUT if not os.environ.get("GOLDEN_CONTROL") else OUT.replace(".json", "_control.json"), "w") as f:
        json.dump({"against": OLD, "checks": res, "passed": len(res) - bad, "of": len(res)}, f, indent=1)
    print(f"{len(res) - bad} of {len(res)}")
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
