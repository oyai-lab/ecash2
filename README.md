# eCash 2.0

Electronic cash for personal AI: payments as private as cash, in any currency at the same rate both ways, with quantum resistance matched to value, and economical at very small values.

This repository holds a reference implementation in Python, with small Rust libraries for faster signature checks, and its tests.

## Layout

- `ecash2/` — the payment network: staked nodes, juries drawn for each account head, checkers, wallets, the exchange counter and its sealed auction, hidden amounts and their proofs, striking of silent places, rings of pending wires, cells and pools.
- `ecash2/recursive/` — recursive proofs for chains of hidden payments (Rust, with a vendored copy of Plonky3 recursion under its own licenses).
- `native/` — optional Rust libraries for batched signature checks; the Python modules fall back to pure Python when they are absent.
- `tests/` — the attack suite (`tests/attacks.py`), which runs each attack with the safeguard that answers it on and off, and tests of each part.

## Running

Python 3.11 or later, with `pynacl`.

```
python3 tests/attacks.py
python3 tests/strike_test.py
```

The full attack suite takes a long time on a small machine; `ECASH2_SLICE=0:12 python3 tests/attacks.py` runs the first twelve attacks.
