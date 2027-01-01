<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# HUBA documentation

> Start here. HUBA is a probabilistic computer: a network of random bits on an FPGA that solves optimisation problems such as Max-Cut.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2027-01-01          |
| Author | Wiktor Ludwichowski |

## What HUBA is for

HUBA solves combinatorial optimisation problems on sparse graphs, for example choosing the fewest hosts to monitor so that every network link is covered (vertex cover) or splitting a network into two groups (Max-Cut). The problem is written as an Ising model and an FPGA updates many p-bits in parallel to find a low-energy state. The project measures whether this is faster and uses less energy than the same algorithm on a CPU, and how the gap changes with problem size.

A C program on the PC, `huba-backend`, prepares the problem and drives the FPGA board over USB-UART. A Python emulator of the board, exact to the bit, lets both sides be tested without hardware. [System overview](02-system-overview.md) shows the chain.

## Getting started

```bash
python -m venv venv && . venv/bin/activate   # Python 3.10 or newer
pip install numpy matplotlib
python -m unittest discover -s tests          # run from the repository root
```

This runs the tests of the Python tools, including the arithmetic that the emulator will use. The emulator itself is not finished and has no tests yet.

Small problems with known answers are in [`examples/`](../examples/README.md).

The backend (C11, CMake) and the FPGA side (Quartus Prime Lite, Terasic DE10-Lite board) are not built yet.

## Reading order

Table 1 lists the documents in the order to read them.

| # | Document | Read it to learn | For |
| - | -------- | ---------------- | --- |
| 1 | [How it works](01-how-it-works.md) | What a p-bit is, what `I`, `J`, `h`, `β`, `E` mean, with a worked example | everyone |
| 2 | [System overview](02-system-overview.md) | The parts of HUBA, where their code lives, how they are tested | everyone |
| 3 | [Hardware contract](03-hardware-contract.md) | The exact rules the backend, the emulator and the FPGA share: data, algorithm, registers, UART | backend, emulator and Verilog authors |
| 4 | [FPGA design](04-fpga-design.md) | Verilog modules, memories, resource budget, build order | Verilog authors |
| 5 | [Python API](05-python-api.md) | The emulator in `tools/hw` | emulator authors |

*Table 1. Documents in reading order.*

## Rules for these documents

- Document 3 is the single source of truth. If code and document 3 disagree, one of them is a bug.
- A change to document 3 goes through a pull request that the backend, the emulator and the Verilog side all approve.
- Format and style follow `docs-template/`.

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
