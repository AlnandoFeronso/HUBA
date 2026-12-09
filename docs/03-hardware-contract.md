<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# Hardware contract v0

> The exact rules shared by the C backend, the FPGA and its Python emulator. All three implement this document; they must agree bit for bit.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2026-12-10          |
| Author | Wiktor Ludwichowski |

## Purpose

Fixes everything that crosses the boundary between the PC and the FPGA. Symbols are explained in [How it works](01-how-it-works.md).

## 1. Limits

The FPGA reports these in registers `CAPS0..2`. The backend reads them, never hard-codes them.

| Name | v0 | Meaning |
| ---- | -- | ------- |
| `MAX_N` | 1024 | Most p-bits |
| `K` | 8 | Units: update engines working in parallel, one random generator each |
| `MAX_COLORS` | 32 | Most colours |
| `MAX_DEG` | 255 | Most neighbours of one p-bit |
| `BANK_ROWS` | 256 | P-bits one unit can hold |
| `BANK_EDGES` | 2048 | Neighbour entries one unit can hold |
| `LUT_DEPTH` | 512 | Entries in the threshold table |

*Table 1. Device limits.*

Conventions: little-endian everywhere, signed values in two's complement. A spin is a bit, `1` = +1, `0` = −1. Packed spins put p-bit `32w + k` in bit `k` of word `w`.

## 2. Problem package

The problem as the backend builds it. Only existing edges are stored, in **CSR** form (all neighbour lists one after another). Each edge is stored twice, once per direction.

| Field | Type | Meaning |
| ----- | ---- | ------- |
| `n` | u16 | number of p-bits |
| `num_colors` | u16 | number of colours `C` |
| `offsets` | u32[n+1] | p-bit `i` owns entries `offsets[i] … offsets[i+1]−1` |
| `neighbors` | u16[nnz] | neighbour `j` of each entry |
| `weights` | i8[nnz] | `J_ij` of each entry |
| `h` | i16[n] | bias |
| `color` | u8[n] | colour |
| `scale`, `offset` | f64 | answer in problem units = `scale·E + offset` (PC only) |

*Table 2. Package fields.*

**Valid only if:** weights are in −127 … 127 and never 0; neighbours of each p-bit are strictly ascending; no self-loops; `J` is symmetric; degree ≤ `MAX_DEG`; no edge joins two p-bits of the same colour. The backend checks this; the FPGA assumes it.

**File format:** 32-byte header (`"HUBP"`, u16 version 0, u16 flags 0, u16 n, u16 num_colors, u32 nnz, f64 scale, f64 offset), then the arrays in table order, each padded to 4 bytes, then a CRC-32 (`zlib.crc32`) of all previous bytes.

## 3. Device image

One memory cannot feed `K` units at once, so each unit gets its own **bank**. The backend builds the banks with this rule: colours ascending, within a colour indices ascending, the `t`-th p-bit goes to unit `t mod K`.

| Region | Per bank | Content |
| ------ | -------- | ------- |
| `ROWS` | one per p-bit of the unit | index `i` and `h_i` |
| `OFFS` | rows + 1 | local CSR offsets into `EDGES`, first is 0 |
| `EDGES` | one per neighbour | `(j, J_ij)` |
| `CROW` | `C + 1` | rows of colour `c` are `CROW[c] … CROW[c+1]−1` |

*Table 3. Content of one bank.*

## 4. Arithmetic

| Step | Rule |
| ---- | ---- |
| local field | `I = h + Σ ±J` over neighbours. 18-bit signed; never overflows |
| table address | `a = clamp(I >> LUT_SHIFT, −256, 255) + 256`, floor shift |
| threshold | `T = LUT[a]`, unsigned 16-bit, meaningful 0 … 32768 |
| random step | `x ^= x << 13; x ^= x >> 17; x ^= x << 5`, 32-bit (xorshift32) |
| random number | `r = x >> 17`, 0 … 32767 |
| decision | `m = +1` if `r < T`, else −1 |
| energy | `E_CUR += 2·s·I` on each flip, 32-bit signed |

*Table 4. Arithmetic.*

The PC builds the table for each `β`: `T = clamp(floor(32768·(1 + tanh(β·i_rep))/2 + 0.5), 0, 32768)` with bin centre `i_rep = (a − 256)·2^s + (2^s − 1)/2`.

Seeds: writing 0 stores `0x9E3779B9`. After reset unit `u` holds `0x9E3779B9·(u+1) mod 2³²`.

## 5. Update algorithm (normative)

```python
def run(dev):                                       # CTRL.START
    dev.SWEEPS_DONE = 0
    for _ in range(dev.SWEEPS):
        if dev.stop_requested: break                # only between sweeps
        for c in range(dev.NUM_COLORS):             # colours ascending
            for u in range(dev.K):                  # parallel in the FPGA
                b = dev.bank[u]
                for r in range(b.CROW[c], b.CROW[c + 1]):          # bank order
                    i, h = b.ROWS[r]
                    I = h + sum(w * dev.s[j] for j, w in b.EDGES[b.OFFS[r]:b.OFFS[r + 1]])
                    T = dev.LUT[min(max(I >> dev.LUT_SHIFT, -256), 255) + 256]
                    dev.x[u] = xorshift32(dev.x[u])                # one step per update
                    m = +1 if (dev.x[u] >> 17) < T else -1
                    if m != dev.s[i]:
                        dev.E_CUR += 2 * dev.s[i] * I
                        dev.s[i] = m
                        dev.FLIP_COUNT += 1
            if dev.E_CUR < dev.BEST_E:              # after each colour, strict
                dev.BEST_E, dev.BEST_STATE = dev.E_CUR, dev.s.copy()
                dev.BEST_SWEEP = dev.SWEEP_TOTAL
        dev.SWEEPS_DONE += 1
        dev.SWEEP_TOTAL += 1
```

- A unit with no p-bits in a colour does not step its generator.
- The order of units is not observable, because p-bits of one colour never read each other.
- `START` continues from the current state. Annealing = new table, run, repeat.

## 6. Registers

32-bit registers at 8-bit addresses. **Idle** = writes rejected while a run is in progress. Reads are allowed at any time. After power-up and `SOFT_RESET` every register not given a reset value below is 0, and so is the spin state.

| Addr | Name | R/W | Meaning |
| ---- | ---- | --- | ------- |
| `0x00` | `ID` | R | `0x48554241` ("HUBA") |
| `0x01` | `VERSION` | R | `[15:8]` major 0, `[7:0]` minor 0 |
| `0x02` | `CAPS0` | R | `[15:0]` MAX_N, `[23:16]` K, `[31:24]` MAX_COLORS |
| `0x03` | `CAPS1` | R | `[15:0]` BANK_EDGES, `[31:16]` BANK_ROWS |
| `0x04` | `CAPS2` | R | `[15:0]` LUT_DEPTH, `[23:16]` MAX_DEG |
| `0x05` | `SCRATCH` | R/W | free, for link tests |
| `0x06` | `CTRL` | W | buttons, see below |
| `0x07` | `STATUS` | R | `[0]` BUSY, `[1]` DONE, `[2]` ERR, `[3]` STOPPED, `[15:8]` error: 1 bad config, 2 bad memory address |
| `0x08` | `SWEEPS` | R/W idle | sweeps in the next run |
| `0x09` | `N` | R/W idle | p-bits in use |
| `0x0A` | `NUM_COLORS` | R/W idle | colours in use |
| `0x0B` | `LUT_SHIFT` | R/W idle | 0 … 15; only bits `[3:0]` are stored |
| `0x0C` | `SEED_IDX` | R/W | unit for `SEED`; +1 after each `SEED` access |
| `0x0D` | `SEED` | R/W idle | generator state of unit `SEED_IDX`; with `SEED_IDX ≥ K` reads 0, writes are dropped and ERR is set with code 1 |
| `0x0E` | `W_ADDR` | R/W | memory address, see below |
| `0x0F` | `W_DATA` | R/W idle | word at `W_ADDR`, then `W_ADDR += 1` |
| `0x10` | `E_CUR` | R/W idle | energy of the current state, signed |
| `0x11` | `BEST_E` | R | best energy, signed; reset `0x7FFFFFFF` |
| `0x12` | `BEST_SWEEP` | R | sweep of the best; `0xFFFFFFFF` = start state |
| `0x13` | `SWEEPS_DONE` | R | sweeps in the last run |
| `0x14` | `SWEEP_TOTAL` | R/W idle | sweeps since reset |
| `0x15` | `FLIP_COUNT` | R/W idle | flips since reset |
| `0x16` | `CYCLES_LO` | R | clock cycles of the last run; reading latches `CYCLES_HI` |
| `0x17` | `CYCLES_HI` | R | high half |
| `0x18` | `LINK_ERRS` | R/W | dropped frames; write clears |
| `0x80`–`0x9F` | `BEST_STATE` | R | best state, packed spins |

*Table 5. Registers.*

`CTRL` bits, applied in the order 3, 4, 2, 0:

| Bit | Name | Effect |
| --- | ---- | ------ |
| 0 | `START` | run, if `1 ≤ N ≤ MAX_N` and `1 ≤ NUM_COLORS ≤ MAX_COLORS`; else ERR |
| 1 | `STOP` | end the run after the current sweep |
| 2 | `CLEAR_BEST` | `BEST_E = E_CUR`, `BEST_STATE = state`, `BEST_SWEEP = 0xFFFFFFFF` |
| 3 | `SOFT_RESET` | all registers and generators to reset values; memory kept |
| 4 | `CLEAR_ERR` | clear ERR and the error code |

*Table 6. CTRL bits.*

- During a run only `STOP` and `SOFT_RESET` act; the other bits are ignored.
- `START` and `SOFT_RESET` clear `DONE` and `STOPPED`. A run that ends sets `DONE`; one ended by `STOP` also sets `STOPPED`.

## 7. Memory

`W_ADDR = [31:24] region | [23:16] bank | [15:0] word`.

| Region | Name | Bank | Word |
| ------ | ---- | ---- | ---- |
| `0x00` | `ROWS` | unit | `[9:0]` i, `[31:16]` h |
| `0x01` | `OFFS` | unit | `[11:0]` offset |
| `0x02` | `EDGES` | unit | `[9:0]` j, `[23:16]` J |
| `0x03` | `CROW` | unit | `[8:0]` row |
| `0x10` | `LUT` | 0 | `[15:0]` entry 2k, `[31:16]` entry 2k+1 |
| `0x11` | `STATE` | 0 | packed spins, the live state |

*Table 7. Memory regions. Only the listed bits are stored; the rest read as 0.*

The engine never changes spins of p-bits `≥ N`; they keep what was last written to `STATE`, and the backend writes 0 there.

A bad address drops the write, reads 0 and sets ERR; `W_ADDR` still increments. Memory is zero after power-up.

## 8. UART link

115200 baud, 8N1, no flow control, **3.3 V only**.

```text
request  (PC → FPGA):  A5 | SEQ | CMD | ADDR | LEN | data (writes) | CRC16
response (FPGA → PC):  5A | SEQ | RESP | LEN | data (reads)       | CRC16
```

- `CMD` bit 0: 1 write, 0 read. Bit 1: address increases after each word.
- `LEN`: 1 … 255 words of 32 bits.
- CRC-16/CCITT-FALSE over everything after the sync byte, low byte first (`binascii.crc_hqx(data, 0xFFFF)`).

| `RESP` | Meaning |
| ------ | ------- |
| `0x00` | OK |
| `0x01` | bad CRC |
| `0x02` | bad `CMD` or `LEN = 0` |
| `0x03` | bad register address, or write to read-only |
| `0x04` | busy: during a run the only allowed write is a one-word write to `CTRL`; reads are always allowed |

*Table 8. Response codes. On any error nothing is executed.*

Rules:

- A frame executes completely or not at all, after its CRC is checked.
- A gap over 20 ms inside a frame drops it, with no response.
- **OK means done:** a write is in memory before its OK is sent. The PC waits for each response before sending the next frame.
- The PC increments `SEQ` for each new frame and resends the same frame with the same `SEQ` if no response comes (up to 3 times).
- A write with the same `SEQ` as the previous write is not executed again; the old response is repeated. After power-up and `SOFT_RESET` there is no previous write, so the first write always executes. Reads are executed again, so before retrying a read of `W_DATA` or `SEED` the PC restores `W_ADDR` or `SEED_IDX`.

## 9. Bit-exactness

For the same bytes in, the emulator and the FPGA send the same bytes out. Exceptions: values read during a run, `CYCLES_*`, `LINK_ERRS`, timeouts, `STOP`, and anything after invalid input.

## 10. Golden vectors

**xorshift32 from 1:** `0x00042021`, `0x04080601`, `0x9DCCA8C5`, `0x1255994F`, `0x8EF917D1`.

**Frames:**

| Exchange | Bytes |
| -------- | ----- |
| read `ID` | `A5 00 00 00 01 E1 94` |
| response | `5A 00 00 01 41 42 55 48 FC 08` |
| write `SWEEPS = 1000` | `A5 01 01 08 01 E8 03 00 00 E6 31` |
| OK | `5A 01 00 00 AC FB` |

*Table 9. Example frames. CRC check: `crc_hqx(b"123456789", 0xFFFF) = 0x29B1`.*

**AND gate:** `h = (1, 1, −2)`, `J_01 = −1`, `J_02 = J_12 = 2`, colours `(0, 1, 2)`, reset seeds, `β = 0.5`, `LUT_SHIFT = 0`, start `(−1, −1, +1)`, `E_CUR = 9`, `CLEAR_BEST`, `SWEEPS = 3`.

| Sweep | p-bit | I | T | r | m | E |
| ----- | ----- | - | - | - | - | - |
| 0 | 0 | 4 | 32179 | 10374 | +1 | 1 |
| 0 | 1 | 2 | 28862 | 20748 | +1 | −3 (best) |
| 0 | 2 | 2 | 28862 | 31665 | −1 | 1 |
| 1 | 0 | −2 | 3906 | 28695 | −1 | −3 |
| 1 | 1 | 0 | 16384 | 24614 | −1 | −3 |
| 1 | 2 | −6 | 81 | 5986 | −1 | −3 |
| 2 | 0 | 0 | 16384 | 15836 | +1 | −3 |
| 2 | 1 | −2 | 3906 | 29433 | −1 | −3 |
| 2 | 2 | −2 | 3906 | 20278 | −1 | −3 |

*Table 10. AND gate run, one row per update.*

Final: `BEST_E = −3`, `BEST_STATE` word 0 = `0x7`, `BEST_SWEEP = 0`, `FLIP_COUNT = 6`, generators of units 0–2 = `0x7BB98F3A`, `0xE5F2B31E`, `0x9E6DAE5B`.

## References

- [1] G. Marsaglia, *Xorshift RNGs*, Journal of Statistical Software 8(14), 2003

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
