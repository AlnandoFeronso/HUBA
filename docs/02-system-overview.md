<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# System overview

> The parts of HUBA, how they connect, where their code lives and how they are tested.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2027-01-01          |
| Author | Wiktor Ludwichowski |

## Purpose

Shows the whole system on one page, so each part can be placed before reading its details.

## The chain

Figure 1 shows the path of one problem. The **backend** is a C program on the PC. It prepares the problem and speaks the bytes of [Hardware contract](03-hardware-contract.md) §8 to the FPGA. The **emulator** is a Python copy of the FPGA: for the same bytes in it must send the same bytes out.

```text
problem
   ▼
C backend (huba-backend)
   problem → J, h
   → graph colouring
   → problem package
   → banks
   → β tables
   → device control
   │  bytes of document 3 §8, serial port, USB-UART 3.3 V
   ▼
FPGA (proposed: DE10-Lite) emulator (Python, tools/hw): same bytes in, same bytes out
```

*Figure 1. From a problem to the device. The FPGA and the emulator must answer with exactly the same bytes.*

Table 1 lists the parts.

| Part               | Code                   | Job                                                                                                                                                                       | Status      |
| ------------------ | ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| backend            | `backend/`             | C program `huba-backend`: turns a problem into `J`, `h`, colours it, builds the problem package, the banks and the `β` tables, and drives the device register by register | planned     |
| contract constants | `tools/hw/contract.py` | Addresses, codes and limits of document 3, for the emulator                                                                                                               | done        |
| arithmetic         | `tools/hw/arithmetic.py` | xorshift32, table, spin packing, for the emulator                                                                                                                         | done        |
| frames             | `tools/hw/frames.py`   | Encode and decode the frames of document 3 §8, for the emulator                                                                                                           | planned     |
| emulator           | `tools/hw/emulator.py` | A Python copy of the FPGA, exact to the bit                                                                                                                               | in progress |
| FPGA               | `fpga/`                | Runs the p-bits, tracks the energy, keeps the best state                                                                                                                  | planned     |

*Table 1. Parts of the chain. Status as of 2027-01-01.*

Python is only the emulator. The FPGA understands only two commands: **read register** and **write register**. Everything else (load, start, result) is a sequence of those, built by the backend. Document 3 lists the registers.

## One run

One run takes these steps in the backend.

1. Read the problem and check it.
2. Open the serial port.
3. Read `ID`, `VERSION` and `CAPS0..2` (document 3 §6) to learn the device limits.
4. Turn the problem (Ising, Max-Cut or vertex cover) into weights `J` and biases `h`.
5. Colour the graph: no edge joins two p-bits of one colour.
6. Build the problem package (document 3 §2) and check it against the limits.
7. Split it into `K` banks (document 3 §3) and write them through `W_ADDR` / `W_DATA`; write the start state, `E_CUR` and `CLEAR_BEST`.
8. Seed the random generators (`SEED_IDX`, `SEED`).
9. For each `β`: build the table (document 3 §4), write `LUT_SHIFT`, the table and `SWEEPS`, write `START`, read `STATUS` until `DONE`.
10. Read `BEST_E`, `BEST_STATE` and the counters, and decode the answer.

## Where the code lives

Figure 2 shows the repository. The folders `backend/` and `fpga/` do not exist yet.

```text
backend/         huba-backend, C11, built with CMake
├── src/
├── include/
├── tests/
└── third_party/ cJSON (JSON parser)
tools/
├── hw/          the emulator: contract, arithmetic, frames, emulator
├── reference/   ideal float model; statistical yardstick only
├── demo/        first p-bit demo ("HELLO WORLD"), not exact
├── maxcut/      Python: Max-Cut graph → J (not part of the chain)
└── viz/         Python: animation of p-bit frames (not part of the chain)
fpga/
├── rtl/         portable Verilog
├── sim/         cocotb tests
└── boards/de10lite/   top level, pins, clock
tests/           Python tests (unittest)
examples/        problem instances
docs/            these documents
```

*Figure 2. Repository layout.*

## Three simulators, three jobs

Table 2 separates the three Python simulators. Only the emulator is part of the system.

| Folder | What it is | Must match the FPGA |
| ------ | ---------- | ------------------- |
| `tools/demo` | Show-off demo | no |
| `tools/reference` | Ideal model with floats | statistically: same distribution of states |
| `tools/hw/emulator.py` | Copy of the FPGA with integers | exactly, byte for byte |

*Table 2. Simulators.*

The backend does not know `tools/reference`.

## Testing

Table 3 lists the test levels.

| Test                                         | Compares                                                    | Must be                                             |
| -------------------------------------------- | ----------------------------------------------------------- | --------------------------------------------------- |
| emulator vs. golden vectors                  | emulator vs. document 3 §10                                 | identical                                           |
| backend vs. golden vectors (`backend/tests`) | backend frames, CRC, tables vs. document 3 §4 and §10       | identical                                           |
| RTL vs. emulator (cocotb)                    | Verilog vs. Python, same input bytes                        | identical                                           |
| emulator vs. reference                       | effect of integer rounding                                  | same distribution                                   |
| board vs. emulator                           | the same request bytes into the board and into the emulator | identical bytes out, except as document 3 §9 allows |

*Table 3. Test levels.*

This is why each part can be built alone: the backend against the golden vectors, the Verilog without the backend (compare with the emulator).

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
