<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# Python API

> The modules of `tools/hw`: the emulator. For whoever writes or uses the emulator.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2027-01-01          |
| Author | Wiktor Ludwichowski |

## Purpose

In HUBA, Python is only the **emulator**: a copy of the FPGA, exact to the bit, used to test the RTL without a board, and as the reference for the board. This document lists what each module of `tools/hw` provides. Behaviour is defined by [Hardware contract](03-hardware-contract.md). Each heading gives the module's status. Modules that are not done describe the intended API.

## Modules

Figure 1 shows how the modules depend on each other.

```text
contract ─┬─► arithmetic ┐
          └─► frames ────┴─► emulator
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

*Table 1. `contract.py`.*

### `arithmetic.py`: shared arithmetic (done)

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

*Table 2. `arithmetic.py`.*

### `frames.py`: frames (planned)

| Function | Returns |
| -------- | ------- |
| `crc16(data)` | CRC-16/CCITT-FALSE |
| `encode_request(seq, cmd, addr, words=None, length=None)` | request bytes |
| `encode_response(seq, resp, words=())` | response bytes |
| `response_length(header)` | full length from the first 4 bytes |
| `decode_request(frame)`, `decode_response(frame)` | `Request` / `Response`; `FrameError` on bad frames |

*Table 3. `frames.py`. The emulator uses the request side; tests use both.*

### `emulator.py`: the FPGA in Python (in progress)

| Method | Behaviour |
| ------ | --------- |
| `Emulator(caps=Caps())` | device after power-up |
| `feed(data, now=0.0)` | bytes from the PC, `now` in seconds for the 20 ms gap rule; responses go to the output buffer |
| `read_tx(n)` | take up to `n` bytes of responses |
| `reg_read(addr)`, `reg_write(addr, value)` | direct register access for tests |

*Table 4. `Emulator`.*

Inside it mirrors the RTL: frame parser, register file, memory, engine. The engine is the pseudocode of the contract, line by line.

## Example

Read `ID` from an emulator in memory. The bytes are the golden vector of document 3 §10.

```python
from tools.hw.contract import Reg
from tools.hw.emulator import Emulator
from tools.hw.frames import decode_response, encode_request

dev = Emulator()
dev.feed(encode_request(seq=0, cmd=0, addr=Reg.ID, length=1))  # A5 00 00 00 01 E1 94
frame = dev.read_tx(64)                                         # 5A 00 00 01 41 42 55 48 FC 08
print(hex(decode_response(frame).words[0]))                     # 0x48554241
```

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
