<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# FPGA design

> How the Verilog is split into modules, what memory it uses and in what order to build it. For whoever writes or tests the RTL.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2026-12-06          |
| Author | Wiktor Ludwichowski |

## Purpose

[Hardware contract](03-hardware-contract.md) says what the FPGA must do; this document proposes how. Board: Terasic DE10-Lite, Intel MAX 10 10M50, about 50k logic elements, 182 M9K memory blocks, 50 MHz. All sizes are estimates until the first synthesis.

## Modules

```text
pin RX ─ sync_2ff ─ uart_rx ─► frame_rx ─► cmd_exec ─► frame_tx ─► uart_tx ─ pin TX
                                              │ register bus
                                              ▼
                                           regfile ───► memory (banks, LUT, state)
                                              │               ▲
                                              ▼               │
                                         pbit_engine ─────────┘
                                              │
                                         K × pbit_unit (each with xorshift32)
```

*Figure 1. Modules. One 50 MHz clock; only pin RX is asynchronous, so it passes two flip-flops first.*

| Module | Job | Estimate |
| ------ | --- | -------- |
| `uart_rx`, `uart_tx` | Bytes on the wire, divider 434 | ~100 LE |
| `frame_rx` | Find `A5`, collect the frame into a 1 KB buffer, check CRC, 20 ms timeout | ~150 LE, 1 M9K |
| `cmd_exec` | Check the frame, then read or write `LEN` registers | ~200 LE |
| `frame_tx` | Build the response | ~100 LE |
| `regfile` | All registers; `CTRL` pulses; `W_ADDR`/`W_DATA` to memory | ~1000 LE |
| `pbit_engine` | Loop over sweeps and colours; energy; best state | ~300 LE |
| `pbit_unit` × K | Update the p-bits of one bank | ~600 LE each |

*Table 1. Modules. LE = logic element.*

Register bus between `cmd_exec` and `regfile`:

```verilog
output [7:0]  reg_addr;   output [31:0] reg_wdata;
output        reg_we, reg_re;
input  [31:0] reg_rdata;  input         reg_ack;
```

## Memory

| Memory | Shape | Copies |
| ------ | ----- | ------ |
| `EDGES` | 2048 × 18 bit | one per unit |
| `ROWS` | 256 × 26 bit | one per unit |
| `OFFS` + `CROW` | 512 × 18 bit | one per unit |
| `LUT` | 512 × 16 bit | one per two units |
| state | 1024 flip-flops | one, read by all units |
| best state | 32 × 32 bit | one |

*Table 2. Memories. The UART writes through port A, the engine reads through port B; never both at once, because writes are rejected during a run.*

The live state sits in flip-flops, not M9K, because every unit reads any bit of it on every cycle.

## Engine

```text
IDLE ─start─► COLOR_RUN ─(all units done)─► COMMIT ─► BEST_CHECK ─(better)─► BEST_COPY
                  ▲                                        │                    │
                  └──────── next colour / next sweep ◄─────┴────────────────────┘
                                         └─ SWEEPS reached or STOP ─► DONE
```

*Figure 2. Engine state machine.*

- **COLOR_RUN:** each unit walks its p-bits of the colour. Per p-bit: one neighbour per cycle into the accumulator, then table, random step, compare. About `degree + 4` cycles.
- **COMMIT:** units do not write the state directly; they queue only the p-bits that flipped, and COMMIT writes them one per cycle. Direct writes from 8 units into 1024 bits would cost about 10k LE. COMMIT also adds the units' energy changes into `E_CUR`.
- **BEST_COPY:** copies the state into the best-state memory in 32 cycles.

## Budget

| Resource | Estimate | Available |
| -------- | -------- | --------- |
| Logic elements | 8k–10k | 49,760 |
| M9K blocks | 54 | 182 |
| Multipliers | 0 | 144 |

*Table 3. Resource estimate.*

| N | Avg. degree | Load time at 115200 baud |
| - | ----------- | ------------------------ |
| 100 | 4 / 8 | 0.5 s / 0.65 s |
| 250 | 4 / 8 | 0.8 s / 1.2 s |
| 500 | 4 / 8 | 1.3 s / 2.1 s |

*Table 4. Problem load time, including frame overhead.*

N = 500 at degree 8 fills about 24 % of each edge bank. One annealing step costs about 0.1 s, almost all of it sending the 1 KB table; 1000 sweeps of N = 500 take only about 15 ms on the FPGA. The link is the bottleneck; 1 Mbaud would cut the table to about 11 ms.

## Build order

| # | Build | Done when |
| - | ----- | --------- |
| 1 | UART RX and TX | the board echoes bytes |
| 2 | frames, `cmd_exec`, `regfile` with `ID` and `SCRATCH` | Python reads `0x48554241` |
| 3 | all registers and memories | memory read-back matches the emulator |
| 4 | `xorshift32` | golden vector passes in cocotb |
| 5 | engine with one unit (`K = 1`) | AND-gate vector matches bit for bit |
| 6 | `K = 8` | Max-Cut N = 100–500 matches the emulator |
| 7 | synthesis | resources checked, 50 MHz met |

*Table 5. Build order. `K` is a parameter, so steps 5 and 6 are the same code.*

## Files

```text
fpga/rtl/      sync_2ff.v uart_rx.v uart_tx.v crc16.v frame_rx.v frame_tx.v
               cmd_exec.v regfile.v pbit_engine.v pbit_unit.v xorshift32.v huba_core.v
fpga/sim/      cocotb tests, one per module plus whole-core tests
fpga/boards/de10lite/   huba_top.v, pin assignment, 50 MHz constraint
```

Pins: adapter TX to `ARDUINO_IO[0]` (FPGA RX), adapter RX to `ARDUINO_IO[1]` (FPGA TX), common ground.

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
