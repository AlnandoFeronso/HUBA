<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# System overview

> The parts of HUBA, how they connect, where their code lives and how they are tested.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2026-12-06          |
| Author | Wiktor Ludwichowski |

## Purpose

Shows the whole system on one page, so each part can be placed before reading its details.

## The chain

```text
problem (e.g. Max-Cut graph)
   │  tools/maxcut           → J, h
   ▼
ProblemPackage             → sparse graph, integer weights, colours
   ▼
Driver                     → "load, anneal, give result" as register reads and writes
   ▼
Transport                  → bytes
   ├── SerialTransport ── USB-UART 3.3 V ──► FPGA (Verilog)
   └── LoopbackTransport ──────────────────► emulator (Python)
```

*Figure 1. From a problem to the device. The FPGA and the emulator must answer with exactly the same bytes.*

| Part | Job | Status |
| ---- | --- | ------ |
| `tools/maxcut` | Turns a graph into weights `J` (and biases `h`) | done |
| `ProblemPackage` | Stores the problem the way the hardware needs it: only existing edges, integers, colours | planned |
| `Driver` | Knows which register to write for each step | planned |
| `Transport` | Moves bytes. The only part that changes between board and emulator | planned |
| FPGA | Runs the p-bits, tracks the energy, keeps the best state | planned |
| emulator | A Python copy of the FPGA, exact to the bit | planned |

*Table 1. Parts of the chain. Status as of 2026-12-07.*

The FPGA understands only two commands: **read register** and **write register**. Everything else (load, start, result) is a sequence of those, built by the Driver. Document 3 lists the registers.

## One run

1. `maxcut_to_ising(graph)` gives `J`.
2. `ProblemPackage.from_dense(J)` gives the sparse graph and colours.
3. `driver.load_problem(pkg)` writes the graph, the start state and its energy.
4. `driver.set_seeds(...)` seeds the random generators.
5. `driver.anneal(betas, sweeps)`: for each `β`, send a new table, start, wait until done.
6. `driver.read_result()` reads the best energy and state.

## Where the code lives

```text
tools/
├── maxcut/      problem → J, h
├── viz/         animation of p-bit frames
├── demo/        first p-bit demo ("HELLO WORLD"), not exact
├── reference/   ideal float model + Backend (JSON, CLI)
└── hw/          everything that speaks the hardware contract
                 done: contract, arith · planned: frames, package, transport, driver, emulator
fpga/          (planned)
├── rtl/         portable Verilog
├── sim/         cocotb tests
└── boards/de10lite/   top level, pins, clock
tests/           pytest
docs/            these documents
```

*Figure 2. Repository layout.*

## Three simulators, three jobs

| Folder | What it is | Must match the FPGA |
| ------ | ---------- | ------------------- |
| `tools/demo` | Show-off demo | no |
| `tools/reference` | Ideal model with floats | statistically: same distribution of states |
| `tools/hw/emulator.py` | Copy of the FPGA with integers | exactly, byte for byte |

*Table 2. Simulators.*

`tools/reference` is only a statistical yardstick and is not part of the final system. Users will call one function that runs a problem on the CPU, the emulator or the board (planned).

## Testing

| Test | Compares | Must be |
| ---- | -------- | ------- |
| emulator vs. golden vectors | emulator vs. document 3 | identical |
| RTL vs. emulator (cocotb) | Verilog vs. Python, same input bytes | identical |
| emulator vs. reference | effect of integer rounding | same distribution |
| board vs. emulator | real hardware | identical |

*Table 3. Test levels.*

This is why each side can be built alone: Python without a board (`LoopbackTransport`), Verilog without the Python Driver (compare with the emulator).

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
