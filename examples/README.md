<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# Example problems

> Small problems with known answers, for anyone who tries out or tests a part of HUBA.

| Field  | Value                         |
|--------|-------------------------------|
| Status | Draft                         |
| Date   | 2027-01-01                    |
| Author | Emilia Łukasiuk               |

## Purpose

Each file holds one problem that is small enough to check by hand, so a wrong result is easy to notice.

## Details

Table 1 lists the problems and their answers. [How it works](../docs/01-how-it-works.md) explains the symbols.

| File | Problem | Lowest `E` | States with the lowest `E` |
| ---- | ------- | ---------- | -------------------------- |
| `square.json` | Max-Cut on a square, with `J = −1` on each edge and `h = 0` | −4 | `(+1, −1, +1, −1)` and `(−1, +1, −1, +1)`, which cut all 4 edges |
| `and-gate.json` | AND gate from [Hardware contract](../docs/03-hardware-contract.md) §10, where p-bits 0 and 1 are the inputs and p-bit 2 is the output | −3 | `(−1, −1, −1)`, `(−1, +1, −1)`, `(+1, −1, −1)` and `(+1, +1, +1)`, which are the rows of the AND truth table |

*Table 1. Example problems.*

The files use the request format of the [reference model](../tools/reference/README.md). The C backend has no input format yet, so the files may change when it gets one.

Run an example from the repository root. The summary should show `best energy: -3.0`.

```bash
python -m tools.reference.main run examples/and-gate.json --result result.json
```

## References

- [1] [How it works](../docs/01-how-it-works.md), the Max-Cut example
- [2] [Hardware contract](../docs/03-hardware-contract.md), §10 Golden vectors

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
