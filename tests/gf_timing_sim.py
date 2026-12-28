import math
import random
import sys

W, U = 17, 15
MED, SIG = 0.040, 0.6
ADV = 0.005
TRIALS = 4000

def delay(r):
    return MED * math.exp(r.gauss(0, SIG))

def trial(r, D, skew, B, rule, withhold_k=0):
    off_s = r.uniform(-skew, skew)
    reveal_sent = D - off_s
    forged_any = 0
    accepted = []
    for v in range(W):
        off_v = r.uniform(-skew, skew)
        c_arr = delay(r) + (D + 1.0 if v < withhold_k else 0.0)
        x_arr = reveal_sent + delay(r)
        f_arr = reveal_sent + delay(r) + ADV
        if rule == "naive":
            ok_c, ok_f = c_arr < x_arr, f_arr < x_arr
        else:
            ok_c, ok_f = c_arr + off_v < D - B, f_arr + off_v < D - B
        forged_any |= ok_f
        if ok_c:
            accepted.append(x_arr)
    done = sorted(accepted)[U - 1] if len(accepted) >= U else None
    return forged_any, done

def run(D, skew, B, rule, withhold_k=0, seed=3151):
    r = random.Random(seed)
    forged = fails = 0
    lat = []
    for _ in range(TRIALS):
        f, d = trial(r, D, skew, B, rule, withhold_k)
        forged += f
        if d is None:
            fails += 1
        else:
            lat.append(d)
    lat.sort()
    p50 = lat[len(lat) // 2] if lat else float("nan")
    p99 = lat[int(len(lat) * 0.99)] if lat else float("nan")
    return forged / TRIALS, fails / TRIALS, p50, p99

def row(label, D, skew, B, rule, k=0):
    f, x, p50, p99 = run(D, skew, B, rule, k)
    print(f"{label:<44} D={D*1000:5.0f} ms skew={skew*1000:6.1f} ms B={B*1000:5.0f} ms  forged {f*100:5.1f}%  "
          f"no-quorum {x*100:5.1f}%  done p50 {p50*1000:6.0f} ms p99 {p99*1000:6.0f} ms")
    return f, x, p99

def main():
    print(f"MODELED, seed 3151, {TRIALS} trials per row; delays and skews ASSUMED as in the header.")
    bad = 0
    print("\n1. Naive rule (arrived before the reveal), good clocks:")
    f, _, _ = row("naive", 0.300, 0.002, 0.0, "naive")
    bad += f == 0
    print("\n2. Timed rule, NTP-grade clocks (skew 2 ms, bound 20 ms):")
    for D in (0.150, 0.200, 0.300, 0.500):
        f, x, _ = row("timed", D, 0.002, 0.020, "timed")
        bad += f > 0
    print("\n3. Timed rule, clocks worse than the bound (skew 200 ms, bound 20 ms):")
    f, _, _ = row("timed, skew past bound", 0.300, 0.200, 0.020, "timed")
    print("\n4. Timed rule, loose clocks with a matching bound (skew 1 s, bound 2 s):")
    for D in (2.5, 3.0):
        f, x, _ = row("timed, seconds-grade clocks", D, 1.0, 2.0, "timed")
        bad += f > 0
    print("\n5. Withheld commitments (timed, D 300 ms, skew 2 ms, bound 20 ms):")
    for k in (2, 3):
        row(f"commitment withheld from {k} of 17", 0.300, 0.002, 0.020, "timed", k)
    print("\nSelf-check:", "PASS" if bad == 0 else f"FAIL ({bad})")
    return 0 if bad == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
