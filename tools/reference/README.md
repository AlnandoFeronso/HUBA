<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# Reference model

> An ideal p-bit network calculated with floating-point numbers, for anyone who checks the statistics of the emulator or the FPGA.

| Field  | Value                         |
|--------|-------------------------------|
| Status | Draft                         |
| Date   | 2027-01-01                    |
| Author | Emilia Łukasiuk               |

## Purpose

The reference model shows which states a p-bit network should visit and how often. It uses floating-point numbers and its own random numbers, so its output can only be compared with the FPGA statistically. The copy that must match the FPGA bit for bit is the emulator in `tools/hw`.

## Details

Table 1 lists the files. The class `Backend` in `fpga_backend.py` is part of this model and has nothing to do with the C program `huba-backend`.

| File | Job |
| ---- | --- |
| `pbit_simulator.py` | The model itself, which updates the p-bits and calculates the energy |
| `fpga_backend.py` | `Backend`, which checks a request, runs the model and builds the result |
| `main.py` | The command line |
| `run_maxcut.py` | A short example of using `Backend` from Python, which writes `maxcut.npy` to the current folder |
| `example_request.json` | An example request, Max-Cut on a square |

*Table 1. Files.*

### Command line

The command reads a request from a JSON file. Run it from the repository root. It needs NumPy.

```bash
python -m tools.reference.main run tools/reference/example_request.json --result result.json --frames run.npy
python -m tools.viz run.npy
```

| Option | Effect |
| ------ | ------ |
| `--result FILE` | Writes the result to `FILE` and prints a short summary. Without it, the whole result is printed as JSON |
| `--frames FILE` | Writes the states to a `.npy` file for the [viewer](../viz/README.md) |

*Table 2. Options.*

If the request is invalid or a file cannot be read, the command prints `error: <message>` and returns exit code 2.

### Request

Only `weights` is required. More problems in this format are in [`examples/`](../../examples/README.md).

| Field | Meaning | Default |
| ----- | ------- | ------- |
| `weights` | `J` as a full square matrix, symmetric, with zeros on the diagonal and at most 1024 p-bits | none |
| `biases` | `h`, one number per p-bit | all 0 |
| `initial_state` | One value per p-bit, either `+1/-1` or `1/0` | random |
| `temperature` | `T = 1/β`, greater than 0 | 1.0 |
| `steps` | Number of sweeps, 1 to 1000 | 1 |
| `seed` | A whole number that makes the run repeatable | random |
| `update` | `async` updates the p-bits one at a time in random order. `sync` updates them all at once and gives wrong statistics, so do not use it for comparisons | `async` |
| `layout` | `[rows, cols]` for the viewer, where `rows × cols` is the number of p-bits | none |

*Table 3. Fields of a request.*

### Result

| Field | Meaning |
| ----- | ------- |
| `num_pbits`, `layout` | Number of p-bits and the layout from the request |
| `frames`, `energies` | State and energy before the first sweep and after each sweep, so `steps + 1` entries |
| `final_state` | The last state |
| `best_state`, `best_energy` | The first state with the lowest energy, and that energy |
| `statistics` | `mean_spin` of each p-bit, `mean_energy`, and `flip_rate`, which is the average share of p-bits that change in one sweep. Both means include the starting state |
| `metadata` | `temperature`, `steps`, `seed` and `update` of the run |

*Table 4. Fields of the result.*

## References

- [1] [How it works](../../docs/01-how-it-works.md), which explains `J`, `h`, `β` and `E`
- [2] [System overview](../../docs/02-system-overview.md), Table 2, which compares the three simulators

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
