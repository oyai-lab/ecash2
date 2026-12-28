import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ecash2 import misstally
from ecash2.core import Lab, Params, seed_preset

PRESET = sys.argv[1] if len(sys.argv) > 1 else "c32"
K = int(sys.argv[2]) if len(sys.argv) > 2 else 3
SEATS = int(sys.argv[3]) if len(sys.argv) > 3 else 160
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "seed",
                   f"seed_tally_steps_{PRESET.replace(':', '_')}.json")

def main():
    name, _, jury = PRESET.partition(":")
    P = Params(**seed_preset(name, signers=jury or None, miss_tally=True))
    t0 = time.perf_counter()
    lab = Lab(P, seats=SEATS, seed=31, stake=10 ** 12)
    heads = []
    for i in range(K):
        a = lab.open_account(f"x{i}", 2_000_000)
        lab.roster.slot_wait(a.head["round"] + 1)
        heads.append(a.head)
    setup = time.perf_counter() - t0
    cnt = {}
    for h in heads:
        for places, _t in misstally.juries(P, lab.roster, h):
            for s in places:
                cnt[s] = cnt.get(s, 0) + 1
    q = max(cnt, key=lambda s: (cnt[s], s))
    lab.set_behavior([q], "silent")
    t = time.perf_counter()
    sts = [(h, misstally.statements(lab, h)) for h in heads]
    ts = time.perf_counter() - t
    t = time.perf_counter()
    for h, v in sts:
        lab.tally_send(h, v)
    proven = lab.tally_close()
    tt = time.perf_counter() - t
    evs = proven.get(q, [])
    h0 = lab.roster.tally_book.heads()[tuple(evs[0]["slot"])]
    t = time.perf_counter()
    ok = misstally.proof_ok(P, lab.roster, evs[0], h0) is None
    tc = time.perf_counter() - t
    jl = misstally.jury_of(P, lab.roster, h0, q)
    res = {"preset": PRESET, "seats": SEATS, "payments": K, "silent_seat_juries": cnt[q], "jury": len(jl[0]),
           "threshold": jl[1], "statements": sum(len(v) for _h, v in sts), "statements_s": round(ts, 4),
           "tally_s": round(tt, 4), "proven": len(evs), "tally_per_pair_s": round(tt / max(1, len(evs)), 4),
           "proof_check_s": round(tc, 5), "proof_ok": ok, "proof_bytes_packed": 32 + 1 + (len(jl[0]) + 7) // 8 + 96,
           "setup_s": round(setup, 1), "basis": "MEASURED, one process, 2-core lab",
           "env": {k: os.environ.get(k) for k in ("ECASH2_BLST", "ECASH2_BATCH_SIGS")}}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w"), indent=1)
    print(json.dumps(res))

if __name__ == "__main__":
    main()
