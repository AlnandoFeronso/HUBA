# Emulator kurdebele

import os
import select
import sys
import time
from pathlib import Path

if __package__:
    from . import arithmetic as arith
    from . import contract as con
    from . import frames
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tools.hw import arithmetic as arith
    from tools.hw import contract as con
    from tools.hw import frames

_CMD_ALLOWED = con.CMD_WRITE | con.CMD_INC  # bits 7:2 of CMD are 0
_FLOAT_EPS = 1e-9  # guards against binary float rounding whn using 'now'

# Masks of memory word
ROWS_MASK = 0xFFFF03FF   # [9:0] i, [31:16] h
OFFS_MASK = 0x00000FFF   # [11:0] offset
EDGES_MASK = 0x00FF03FF  # [9:0] j, [23:16] J
CROW_MASK = 0x000001FF   # [8:0] row

_INDEX_MASK = 0x3FF  # 10-bit p-bit index i / j in ROWS and EDGES
H_SHIFT = 16
W_SHIFT = 16
NIBBLE_MASK = 0x0F  # LUT_SHIFT stores only bits [3:0]


class Emulator:
    def __init__(self, caps: con.Caps | None = None, baudrate: int = 115200, timeout: float = 1, verbose: bool = False):
        self.caps = caps if caps is not None else con.Caps()
        self.baudrate = baudrate
        self.timeout = timeout
        self.verbose = verbose

        # PTY
        self.master_fd = None
        self.slave_fd = None
        self.port = None
        self._running = False

        # UART byte buffers and timing of the last received byte
        self._rx = bytearray()
        self._tx = bytearray()
        self._last_rx_time: float | None = None

        # SEQ stuff
        self._last_write_seq: int | None = None
        self._last_write_response = b""

        # M9K memories
        k = self.caps.k
        self._rows = [[0] * self.caps.bank_rows for _ in range(k)]
        self._offs = [[0] * (self.caps.bank_rows + 1) for _ in range(k)]
        self._edges = [[0] * self.caps.bank_edges for _ in range(k)]
        self._crow = [[0] * (self.caps.max_colors + 1) for _ in range(k)]
        self._lut = [0] * (self.caps.lut_depth // 2)

        # flip-flops
        self._state_words_len = max(con.BEST_STATE_WORDS, con.state_words(self.caps.max_n))
        self._state = [0] * self._state_words_len
        self._best_state = [0] * con.BEST_STATE_WORDS
        self._seeds = [0] * k

        self._regs: dict[int, int] = {}
        self._busy = False
        self._done = False
        self._err = False
        self._err_code = con.ErrCode.NONE
        self._stopped = False
        self._stop_requested = False
        self._cycles = 0
        self._cycles_hi_latched = 0
        self._link_errs = 0

        self._reset_registers_and_generators()

    # -------------------------- from docs --------------------------

    def feed(self, data, now: float = 0.0) -> None:
        now = float(now)

        if self._rx and self._last_rx_time is not None:
            if now - self._last_rx_time > con.FRAME_TIMEOUT_S + _FLOAT_EPS:
                self._rx.clear()
                self._last_rx_time = None
                self._link_errs = (self._link_errs + 1) & con.M32

        if data:
            self._rx.extend(bytes(data))
            self._last_rx_time = now

        self._drain_frames()

    def read_tx(self, n: int) -> bytes:
        n = max(0, int(n))
        out = bytes(self._tx[:n])
        del self._tx[:n]
        return out

    # ---------------------------- unix port emulation -----------------------------------

    def create_device(self) -> bool:
        try:
            import pty
            import tty
        except ImportError as exc:
            print(f"Error: cannot create pseudo-terminals on this platform: {exc}")
            return False

        try:
            self.close_device()
            self.master_fd, self.slave_fd = pty.openpty()
            tty.setraw(self.slave_fd)
            self.port = os.ttyname(self.slave_fd)

            print("HUBA emulator created")
            print(f"Port: {self.port}")
            return True
        except Exception as exc:
            print(f"Error: {exc}")
            self.close_device()
            return False

    def stop_emulation(self) -> None:
        # only for tests
        self._running = False

    def emulate_device(self):
        if self.master_fd is None and not self.create_device():
            return

        print("Emulator started")
        self._running = True

        try:
            while self._running and self.master_fd is not None:
                try:
                    ready, _, _ = select.select([self.master_fd], [], [], 0.005)
                except (OSError, ValueError):
                    break

                now = time.monotonic()
                if ready:
                    try:
                        data = os.read(self.master_fd, 1024)
                    except OSError:
                        time.sleep(0.005)
                        continue

                    if data:
                        if self.verbose:
                            print(f"Got {data.hex(' ')}")
                        self.feed(data, now=now)

                self.feed(b"", now=time.monotonic())

                pending = self.read_tx(65536)
                while pending and self.master_fd is not None:
                    try:
                        written = os.write(self.master_fd, pending)
                        pending = pending[written:]
                    except OSError:
                        break
        except KeyboardInterrupt:
            print("Stopping")
        finally:
            self._running = False

    def close_device(self):
        for fd in (self.master_fd, self.slave_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

        self.master_fd = None
        self.slave_fd = None
        self.port = None
        self._running = False

    # ------------------------------ UART/whatever emulation ------------------------------

    def _drain_frames(self) -> None:
        while True:
            try:
                sync = self._rx.index(con.SYNC_REQ)
            except ValueError:
                self._rx.clear()
                break

            if sync:
                del self._rx[:sync]
            if len(self._rx) < 7:
                break

            cmd = self._rx[2]
            length = self._rx[4]
            data_length = length * 4 if (cmd & con.CMD_WRITE) else 0
            frame_length = 7 + data_length

            if len(self._rx) < frame_length:
                break

            frame = bytes(self._rx[:frame_length])
            del self._rx[:frame_length]
            self._handle_frame(frame)

    def _queue_response(self, seq: int, resp: con.Resp, words=()) -> bytes:
        encoded = frames.encode_response(seq, resp, words)
        self._tx.extend(encoded)
        return encoded

    def _handle_frame(self, frame: bytes) -> None:
        seq, cmd, addr, length = frame[1], frame[2], frame[3], frame[4]
        is_write = bool(cmd & con.CMD_WRITE)

        expected_crc = frames.crc16(frame[1:-2])
        received_crc = int.from_bytes(frame[-2:], byteorder="little")
        if expected_crc != received_crc:
            self._link_errs = (self._link_errs + 1) & con.M32
            self._queue_response(seq, con.Resp.ERR_CRC)
            return

        if (cmd & ~_CMD_ALLOWED) or length == 0:
            self._queue_response(seq, con.Resp.ERR_CMD)
            return

        if cmd & con.CMD_INC:
            addrs = [(addr + i) & 0xFF for i in range(length)]
        else:
            addrs = [addr] * length

        for a in addrs:
            if not con.is_register(a):
                self._queue_response(seq, con.Resp.ERR_ADDR)
                return
            if is_write and con.is_read_only(a):
                self._queue_response(seq, con.Resp.ERR_ADDR)
                return

        if self._busy and is_write:
            if not (length == 1 and addr == int(con.Reg.CTRL)):
                self._queue_response(seq, con.Resp.ERR_BUSY)
                return

        if is_write and self._last_write_seq is not None and seq == self._last_write_seq:
            self._tx.extend(self._last_write_response)
            return

        if is_write:
            data = frame[5:-2]
            words = [int.from_bytes(data[4 * i:4 * i + 4], byteorder="little") for i in range(length)]
            resp_bytes = frames.encode_response(seq, con.Resp.OK, ())
            self._last_write_seq = seq
            self._last_write_response = resp_bytes
            for a, w in zip(addrs, words):
                self.reg_write(a, w)
            self._tx.extend(resp_bytes)
        else:
            words = [self.reg_read(a) for a in addrs]
            self._tx.extend(frames.encode_response(seq, con.Resp.OK, words))

    # ------------------------------------- Registers -------------------------------------

    def reg_read(self, addr: int) -> int:
        if not con.is_register(addr):
            return 0

        if addr == con.Reg.ID:
            return con.ID
        if addr == con.Reg.VERSION:
            return ((con.VERSION_MAJOR & 0xFF) << 8) | (con.VERSION_MINOR & 0xFF)
        if addr in (con.Reg.CAPS0, con.Reg.CAPS1, con.Reg.CAPS2):
            return self.caps.to_regs()[addr - con.Reg.CAPS0]
        if addr == con.Reg.CTRL:
            return 0  # write-only reads as 0
        if addr == con.Reg.STATUS:
            return self._status_value()
        if addr == con.Reg.SEED:
            idx = self._regs[int(con.Reg.SEED_IDX)]
            if idx < self.caps.k:
                value = self._seeds[idx]
            else:
                value = 0
                self._set_err(con.ErrCode.BAD_CONFIG)
            self._regs[int(con.Reg.SEED_IDX)] = (idx + 1) & con.M32
            return value
        if addr == con.Reg.W_DATA:
            w_addr = self._regs[int(con.Reg.W_ADDR)]
            value = self._mem_read(w_addr)
            self._regs[int(con.Reg.W_ADDR)] = (w_addr + 1) & con.M32
            return value
        if addr == con.Reg.CYCLES_LO:
            self._cycles_hi_latched = (self._cycles >> 32) & con.M32
            return self._cycles & con.M32
        if addr == con.Reg.CYCLES_HI:
            return self._cycles_hi_latched
        if addr == con.Reg.LINK_ERRS:
            return self._link_errs
        if con.Reg.BEST_STATE <= addr < con.Reg.BEST_STATE + con.BEST_STATE_WORDS:
            return self._best_state[addr - con.Reg.BEST_STATE]
        if addr in self._regs:
            return self._regs[addr] & con.M32
        return 0

    def reg_write(self, addr: int, value: int) -> None:
        value &= con.M32
        if not con.is_register(addr) or con.is_read_only(addr):
            return
        if self._busy and addr != con.Reg.CTRL:
            return

        if addr == con.Reg.CTRL:
            self._write_ctrl(value)
            return
        if addr == con.Reg.LINK_ERRS:
            self._link_errs = 0
            return
        if addr == con.Reg.SEED:
            idx = self._regs[int(con.Reg.SEED_IDX)]
            if idx < self.caps.k:
                self._seeds[idx] = value if value != 0 else con.SEED_ZERO_REPLACEMENT
            else:
                self._set_err(con.ErrCode.BAD_CONFIG)
            self._regs[int(con.Reg.SEED_IDX)] = (idx + 1) & con.M32
            return
        if addr == con.Reg.W_DATA:
            w_addr = self._regs[int(con.Reg.W_ADDR)]
            self._mem_write(w_addr, value)
            self._regs[int(con.Reg.W_ADDR)] = (w_addr + 1) & con.M32
            return
        if addr == con.Reg.LUT_SHIFT:
            value &= NIBBLE_MASK

        if addr in self._regs:
            self._regs[addr] = value

    def _set_err(self, code: con.ErrCode) -> None:
        self._err = True
        self._err_code = con.ErrCode(code)

    def _clear_err(self) -> None:
        self._err = False
        self._err_code = con.ErrCode.NONE

    def _status_value(self) -> int:
        flags = 0
        if self._busy:
            flags |= int(con.Status.BUSY)
        if self._done:
            flags |= int(con.Status.DONE)
        if self._err:
            flags |= int(con.Status.ERR)
        if self._stopped:
            flags |= int(con.Status.STOPPED)
        return (flags | (int(self._err_code) << con.STATUS_ERR_SHIFT)) & con.M32

    # ---------------------------------- Memory -----------------------------

    def _mem_region_info(self, region: int, bank: int, index: int):
        """Returns (list_storage, mask) for word address, else None."""
        if region in con.BANK_REGIONS:
            if not 0 <= bank < self.caps.k:
                return None
            if region == con.Region.ROWS:
                if index >= self.caps.bank_rows:
                    return None
                return self._rows[bank], ROWS_MASK
            if region == con.Region.OFFS:
                if index >= self.caps.bank_rows + 1:
                    return None
                return self._offs[bank], OFFS_MASK
            if region == con.Region.EDGES:
                if index >= self.caps.bank_edges:
                    return None
                return self._edges[bank], EDGES_MASK
            # Region.CROW
            if index >= self.caps.max_colors + 1:
                return None
            return self._crow[bank], CROW_MASK

        if region in con.GLOBAL_REGIONS:
            if bank != 0:
                return None
            if region == con.Region.LUT:
                if index >= self.caps.lut_depth // 2:
                    return None
                return self._lut, con.M32
            # Region.STATE
            if index >= con.state_words(self.caps.max_n):
                return None
            return self._state, con.M32

        return None

    def _mem_read(self, w_addr: int) -> int:
        region, bank, index = con.split_mem_addr(w_addr & con.M32)
        info = self._mem_region_info(region, bank, index)
        if info is None:
            self._set_err(con.ErrCode.BAD_MEM_ADDR)
            return 0
        mem, mask = info
        return mem[index] & mask

    def _mem_write(self, w_addr: int, value: int) -> None:
        region, bank, index = con.split_mem_addr(w_addr & con.M32)
        info = self._mem_region_info(region, bank, index)
        if info is None:
            self._set_err(con.ErrCode.BAD_MEM_ADDR)
            return
        mem, mask = info
        mem[index] = value & mask

    # ---------------------------------- CTRL and engine --------------------------------

    def _reset_registers_and_generators(self) -> None:
        self._regs = {
            int(con.Reg.SCRATCH): 0,
            int(con.Reg.SWEEPS): 0,
            int(con.Reg.N): 0,
            int(con.Reg.NUM_COLORS): 0,
            int(con.Reg.LUT_SHIFT): 0,
            int(con.Reg.SEED_IDX): 0,
            int(con.Reg.W_ADDR): 0,
            int(con.Reg.E_CUR): 0,
            int(con.Reg.BEST_E): con.BEST_E_RESET & con.M32,
            int(con.Reg.BEST_SWEEP): con.BEST_SWEEP_NONE & con.M32,
            int(con.Reg.SWEEPS_DONE): 0,
            int(con.Reg.SWEEP_TOTAL): 0,
            int(con.Reg.FLIP_COUNT): 0,
        }
        self._seeds = [con.reset_seed(u) & con.M32 for u in range(self.caps.k)]
        self._best_state = [0] * con.BEST_STATE_WORDS
        self._state = [0] * self._state_words_len

        self._busy = False
        self._done = False
        self._err = False
        self._err_code = con.ErrCode.NONE
        self._stopped = False
        self._stop_requested = False
        self._cycles = 0
        self._cycles_hi_latched = 0
        self._link_errs = 0

        self._last_write_seq = None
        self._last_write_response = b""

    def _write_ctrl(self, value: int) -> None:
        if self._busy:
            if value & con.Ctrl.SOFT_RESET:
                self._reset_registers_and_generators()
                return
            if value & con.Ctrl.STOP:
                self._stop_requested = True
            return

        if value & con.Ctrl.SOFT_RESET:
            self._reset_registers_and_generators()
        if value & con.Ctrl.CLEAR_ERR:
            self._clear_err()
        if value & con.Ctrl.CLEAR_BEST:
            self._regs[int(con.Reg.BEST_E)] = self._regs[int(con.Reg.E_CUR)] & con.M32
            self._best_state = self._state[:con.BEST_STATE_WORDS].copy()
            self._regs[int(con.Reg.BEST_SWEEP)] = con.BEST_SWEEP_NONE & con.M32
        if value & con.Ctrl.START:
            self._start()

    def _start(self) -> None:
        self._done = False
        self._stopped = False
        self._stop_requested = False

        n = self._regs[int(con.Reg.N)]
        num_colors = self._regs[int(con.Reg.NUM_COLORS)]
        if not (1 <= n <= self.caps.max_n and 1 <= num_colors <= self.caps.max_colors):
            self._set_err(con.ErrCode.BAD_CONFIG)
            return

        self._run()

    def _spin(self, i: int) -> int:
        return 1 if (self._state[i >> 5] >> (i & 31)) & 1 else -1

    def _lut_entry(self, addr: int) -> int:
        word = self._lut[addr >> 1]
        if addr & 1:
            return (word >> 16) & 0xFFFF
        return word & 0xFFFF

    def _run(self) -> None:
        self._busy = True
        self._done = False
        self._stopped = False

        sweeps = self._regs[int(con.Reg.SWEEPS)]
        num_colors = self._regs[int(con.Reg.NUM_COLORS)]
        shift = self._regs[int(con.Reg.LUT_SHIFT)] & NIBBLE_MASK

        self._regs[int(con.Reg.SWEEPS_DONE)] = 0
        self._cycles = 0
        stopped = False

        for _ in range(sweeps):
            if self._stop_requested:
                stopped = True
                break

            for c in range(num_colors):
                for u in range(self.caps.k):
                    crow = self._crow[u]
                    r_begin = crow[c]
                    r_end = crow[c + 1]
                    rows_u = self._rows[u]
                    offs_u = self._offs[u]
                    edges_u = self._edges[u]

                    for r in range(r_begin, r_end):
                        row_word = rows_u[r]
                        i = row_word & _INDEX_MASK
                        h = arith.to_signed((row_word >> H_SHIFT) & 0xFFFF, 16)

                        o0 = offs_u[r]
                        o1 = offs_u[r + 1]
                        field = h
                        for e in range(o0, o1):
                            edge_word = edges_u[e]
                            j = edge_word & _INDEX_MASK
                            w = arith.to_signed((edge_word >> W_SHIFT) & 0xFF, 8)
                            field += w * self._spin(j)

                        t_addr = arith.lut_address(field, shift)
                        threshold = self._lut_entry(t_addr)

                        x = arith.xorshift32(self._seeds[u])
                        self._seeds[u] = x
                        m = 1 if arith.rand15(x) < threshold else -1

                        s_old = self._spin(i)
                        if m != s_old:
                            self._regs[int(con.Reg.E_CUR)] = (self._regs[int(con.Reg.E_CUR)] + 2 * s_old * field) & con.M32
                            self._state[i >> 5] ^= 1 << (i & 31)
                            self._regs[int(con.Reg.FLIP_COUNT)] = (self._regs[int(con.Reg.FLIP_COUNT)] + 1) & con.M32

                        self._cycles += max(0, o1 - o0) + 4

                if arith.to_signed(self._regs[int(con.Reg.E_CUR)], 32) < arith.to_signed(self._regs[int(con.Reg.BEST_E)], 32):
                    self._regs[int(con.Reg.BEST_E)] = self._regs[int(con.Reg.E_CUR)]
                    self._best_state = self._state[:con.BEST_STATE_WORDS].copy()
                    self._regs[int(con.Reg.BEST_SWEEP)] = self._regs[int(con.Reg.SWEEP_TOTAL)]

            self._regs[int(con.Reg.SWEEPS_DONE)] = (self._regs[int(con.Reg.SWEEPS_DONE)] + 1) & con.M32
            self._regs[int(con.Reg.SWEEP_TOTAL)] = (self._regs[int(con.Reg.SWEEP_TOTAL)] + 1) & con.M32

        self._busy = False
        self._done = True
        self._stopped = stopped


if __name__ == "__main__":
    emulator = Emulator()

    if emulator.create_device():
        try:
            emulator.emulate_device()
        finally:
            emulator.close_device()

# tested on wsl with:
# python3 -m serial.tools.miniterm /dev/pts/2 115200
# python3 -c "import serial, time; s=serial.Serial('/dev/pts/2', 115200, timeout=1); s.write(bytes.fromhex('A5 01 01 08 01 E8 03 00 00 E6 31')); time.sleep(0.2); print(s.read_all().hex(' ').upper())"
