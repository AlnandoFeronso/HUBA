<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# HUBA documentation

> Start here. HUBA is a probabilistic computer: a network of random bits on an FPGA that solves optimisation problems such as Max-Cut.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2026-12-06          |
| Author | Wiktor Ludwichowski |

## What HUBA is for

HUBA solves combinatorial optimisation problems on sparse graphs, for example choosing the fewest hosts to monitor so that every network link is covered (vertex cover) or splitting a network into two groups (Max-Cut). The problem is written as an Ising model and an FPGA updates many p-bits in parallel to find a low-energy state. The project measures whether this is faster and uses less energy than the same algorithm on a CPU, and how the gap changes with problem size.

## Getting started

```bash
python -m venv venv && . venv/bin/activate   # Python 3.10 or newer
pip install numpy
python -m unittest discover -s tests          # run from the repository root
```

The FPGA side needs Quartus Prime Lite and a Terasic DE10-Lite board; it is not built yet.

## Reading order

| # | Document | Read it to learn | For |
| - | -------- | ---------------- | --- |
| 1 | [How it works](01-how-it-works.md) | What a p-bit is, what `I`, `J`, `h`, `β`, `E` mean, with a worked example | everyone |
| 2 | [System overview](02-system-overview.md) | The parts of HUBA, where their code lives, how they are tested | everyone |
| 3 | [Hardware contract](03-hardware-contract.md) | The exact rules the Python side and the FPGA share: data, algorithm, registers, UART | Python and Verilog authors |
| 4 | [FPGA design](04-fpga-design.md) | Verilog modules, memories, resource budget, build order | Verilog authors |
| 5 | [Python API](05-python-api.md) | Modules and functions of `tools/hw` | Python authors |

*Table 1. Documents in reading order.*

## Rules for these documents

- Document 3 is the single source of truth. If code and document 3 disagree, one of them is a bug.
- A change to document 3 goes through a pull request that both the Python and the Verilog side approve.
- Format and style follow `docs-template/`.

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
