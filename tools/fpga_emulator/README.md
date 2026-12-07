<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# FPGA emulator

> Run the Python FPGA emulator with Max-Cut or a JSON request file.

| Field  | Value              |
|--------|--------------------|
| Status | Draft              |
| Date   | YYYY-MM-DD                    |
| Author | Your name                     |

## Purpose

Why this document exists and what question it answers.

## Details

### Request format

Send a JSON object with a `weights` array of rows. The matrix must be nonempty, square, and symmetric, with a zero diagonal and finite numeric weights. The backend rejects integer weights with an absolute value greater than `2^53`.

### Usage


```bash
python -m tools.fpga_emulator.run_maxcut
python tools/fpga_emulator/main.py run tools/fpga_emulator/example_request.json
```

The file command prints a validation error to standard error and exits with status `2` for an invalid request.


## References

- [1] Name of a source, link or related document

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
