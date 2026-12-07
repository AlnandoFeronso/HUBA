<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# Python API

> The modules of `tools/hw` and their main functions. For whoever writes or uses the Python side.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2026-12-06          |
| Author | Wiktor Ludwichowski |

## Purpose

Lists what each module of `tools/hw` provides. Behaviour is defined by [Hardware contract](03-hardware-contract.md). Each heading gives the module's status; planned modules describe the intended API.

## Modules

```text
contract ─┬─► arith ──┬─► package ──┐
          └─► frames ─┤             ├─► driver
                      └─► emulator ─┴─► transport
```

*Figure 1. Dependencies. Write them in this order.*

### `contract.py`: constants (done)

| Name | Meaning |
| ---- | ------- |
| `Reg`, `Ctrl`, `Status`, `ErrCode`, `Resp`, `Region` | addresses, bits and codes |
| `Caps` | device limits; `to_regs()`, `from_regs()` |
| `mem_addr(region, bank, index)`, `split_mem_addr(addr)` | build and split a `W_ADDR` value |
| `reset_seed(u)`, `state_words(n)` | reset generator state; words for `n` spins |
| `is_register(addr)`, `is_read_only(addr)` | address checks |

### `arith.py`: shared arithmetic (done)

| Function | Returns |
| -------- | ------- |
| `xorshift32(x)` | next generator state |
| `rand15(x)` | `x >> 17` |
| `lut_address(I, shift)` | table address 0 … 511 |
| `lut_entry(beta, a, shift)`, `make_lut(beta, shift)` | one threshold; the whole table |
| `pack_lut(lut)`, `unpack_lut(words)` | table ↔ 32-bit words |
| `pick_shift(i_max, beta)` | default `LUT_SHIFT` |
| `pack_spins(state)`, `unpack_spins(words, n)` | ±1 vector ↔ words |
| `to_signed(v, bits)`, `to_unsigned(v, bits)` | sign conversion |

### `frames.py`: UART frames (in progress)

| Function | Returns |
| -------- | ------- |
| `crc16(data)` | CRC-16/CCITT-FALSE |
| `encode_request(seq, cmd, addr, words=None, length=None)` | request bytes |
| `encode_response(seq, resp, words=())` | response bytes |
| `response_length(header)` | full length from the first 4 bytes |
| `decode_request(frame)`, `decode_response(frame)` | `Request` / `Response`; `FrameError` on bad frames |

### `package.py`: the problem (planned)

| Name | Returns |
| ---- | ------- |
| `ProblemPackage.from_dense(J, h=None, colors=None)` | package from a matrix; colours greedily if none given |
| `.validate(caps=None)` | nothing; `PackageError` names the broken rule |
| `.energy(state)`, `.field(state, i)`, `.i_max()`, `.objective(E)` | energy, local field, largest `|I|`, answer in problem units |
| `.to_bytes()`, `ProblemPackage.from_bytes(data)` | file format |
| `greedy_coloring(n, offsets, neighbors)` | colour of each p-bit |
| `build_image(pkg, caps)` | list of `K` banks |
| `bank_words(bank)` | 32-bit words per region |

### `transport.py`: moving bytes (planned)

| Class | Behaviour |
| ----- | --------- |
| `Transport` | protocol: `send(data)`, `recv(n)` returns up to `n` bytes, fewer on timeout |
| `SerialTransport(port, baudrate=115200, timeout=0.1)` | the board, through pyserial |
| `LoopbackTransport(device, corrupt=None)` | the emulator in memory; `corrupt` damages bytes for tests |

### `emulator.py`: the FPGA in Python (planned)

| Method | Behaviour |
| ------ | --------- |
| `Emulator(caps=Caps())` | device after power-up |
| `feed(data, now=0.0)` | bytes from the PC; responses go to the output buffer |
| `read_tx(n)` | take up to `n` bytes of responses |
| `reg_read(addr)`, `reg_write(addr, value)` | direct register access for tests |

Inside it mirrors the RTL: frame parser, register file, memory, engine. The engine is the pseudocode of the contract, line by line.

### `driver.py`: what the frontend calls (planned)

| Method | Behaviour |
| ------ | --------- |
| `Driver(transport, retries=3)` | |
| `write_reg`, `read_reg`, `write_regs`, `read_regs` | registers, with retries |
| `write_mem(mem_addr, words)`, `read_mem(mem_addr, n)` | memory through `W_ADDR`/`W_DATA` |
| `caps()` | checks `ID` and version, returns `Caps` |
| `load_problem(pkg, state=None)` | banks, start state, its energy, `CLEAR_BEST` |
| `set_seeds(seeds)` | seeds all units; returns the seeds used |
| `load_lut(beta, shift=None)` | sends the table; returns the shift used |
| `run(sweeps)` | `START`, then waits for `DONE` |
| `anneal(betas, sweeps_per_step)` | `load_lut` + `run` for each `β`, then `read_result` |
| `read_result()` | `Result`: best energy, best state, best sweep, counters |

Errors: `LinkError` (no valid response after retries), `DeviceError` (error response or `STATUS.ERR`).

## Example

```python
from tools.maxcut.maxcut import maxcut_to_ising
from tools.hw.package import ProblemPackage
from tools.hw.driver import Driver
from tools.hw.transport import LoopbackTransport
from tools.hw.emulator import Emulator

J, s0 = maxcut_to_ising(4, [(0, 1), (1, 2), (2, 3), (3, 0)], seed=1)
pkg = ProblemPackage.from_dense(J)
dev = Driver(LoopbackTransport(Emulator()))    # or SerialTransport("/dev/ttyUSB0")
dev.load_problem(pkg, state=s0)
dev.set_seeds(1)
result = dev.anneal([0.2, 0.5, 1.0, 2.0], sweeps_per_step=100)
print(pkg.objective(result.best_energy), result.best_state)
```

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
