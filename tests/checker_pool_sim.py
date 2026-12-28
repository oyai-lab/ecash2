import json, os, sys, time
from fractions import Fraction as F
from math import comb, sqrt
import numpy as np

N_POOL, K_BAD, n, m, VMIN = 3000, 1000, 20, 12, 5
q = F(m, n)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "checker_pool_sim.json")

def tail_ge(k_tot, k, p):
    return sum(comb(k_tot, j) * p ** j * (1 - p) ** (k_tot - j) for j in range(k, k_tot + 1))

def eps(pc):
    num = den = F(0)
    for c in range(n + 1):
        pa = tail_ge(c, VMIN, q)
        num += pc(c) * pa * (1 - q) ** (n - c)
        den += pc(c) * pa
    return num / den, den

def main():
    draws = int(sys.argv[1]) if len(sys.argv) > 1 else 200_000_000
    f = F(K_BAD, N_POOL)
    e_bin, _ = eps(lambda c: comb(n, c) * f ** c * (1 - f) ** (n - c))
    e_hyp, p_att = eps(lambda c: F(comb(K_BAD, c) * comb(N_POOL - K_BAD, n - c), comb(N_POOL, n)))
    rng = np.random.default_rng(3000)
    att = win = 0
    chunk, done, t0 = 10_000_000, 0, time.time()
    while done < draws:
        k = min(chunk, draws - done)
        c = rng.hypergeometric(K_BAD, N_POOL - K_BAD, n, size=k)
        sc = rng.binomial(c, m / n)
        sh = rng.binomial(n - c, m / n)
        a = sc >= VMIN
        att += int(a.sum())
        win += int((a & (sh == 0)).sum())
        done += k
    sim = win / att
    se = sqrt(sim * (1 - sim) / att)
    res = dict(
        what="eps per attempt, 20 checker places, mean 12 selected, minimum 5, a third of a 3,000-seat pool corrupt",
        binomial=dict(value=float(e_bin), basis="DERIVED, exact fractions, Bin(20, 1/3)"),
        finite_pool=dict(value=float(e_hyp), basis="DERIVED, exact fractions, Hypergeom(3000, 1000, 20)"),
        simulation=dict(value=sim, std_error=se, draws=draws, attempts=att, finals=win, seed=3000,
                        seconds=round(time.time() - t0, 1), basis="MEASURED by simulation, numpy default_rng"),
        attempt_rate=float(p_att),
        finding=(f"Exact: finite pool {float(e_hyp):.3g}, binomial {float(e_bin):.3g}. Simulation {sim:.3g} with one "
                 f"standard error {se:.2g}: {abs(sim - float(e_hyp)) / se:.1f} SE from the finite-pool value, "
                 f"{abs(sim - float(e_bin)) / se:.1f} SE from the binomial. At this many draws the simulation cannot "
                 "tell the two apart; the exact finite-pool value is the figure to cite for a 3,000-seat pool, and the "
                 "binomial is a close, slightly high guide (about 1.6 percent above)."),
    )
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w"), indent=1)
    print(json.dumps(res, indent=1))

if __name__ == "__main__":
    main()
