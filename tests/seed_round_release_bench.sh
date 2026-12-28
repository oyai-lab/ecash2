#!/bin/sh
N=${N:-6}; D=results/seed/round_release/bench; mkdir -p $D
i=0
for arm in off on on off on off off on; do
  i=$((i+1)); ECASH2_BLST=1 ECASH2_BATCH_SIGS=1 python3 tests/seed_round_release_bench.py $arm $N $D/p${i}_$arm.json || exit 1
done
