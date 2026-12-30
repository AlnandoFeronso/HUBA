import unittest

from tools.hw import contract as con
from tools.hw import frames
from tools.hw.emulator import Emulator


class Bus:
    """Minimal UART master helper for register/memory tests."""

    def __init__(self, dev: Emulator):
        self.dev = dev
        self.seq = 1

    def next_seq(self) -> int:
        s = self.seq
        self.seq = (self.seq + 1) & 0xFF
        return s

    def raw(self, seq, cmd, addr, words=None, length=None):
        frame = frames.encode_request(seq, cmd, addr, words=words, length=length)
        self.dev.feed(frame)
        return frames.decode_response(self.dev.read_tx(65536))

    def write(self, addr, words, inc=False, seq=None):
        if isinstance(words, int):
            words = [words]
        if seq is None:
            seq = self.next_seq()
        cmd = con.CMD_WRITE | (con.CMD_INC if inc else 0)
        resp = self.raw(seq, cmd, addr, words=words)
        if resp.resp != con.Resp.OK:
            raise AssertionError(f"UART write failed: {resp}")
        return resp

    def read(self, addr, length=1, inc=False, seq=None):
        if seq is None:
            seq = self.next_seq()
        cmd = con.CMD_INC if inc else 0
        resp = self.raw(seq, cmd, addr, length=length)
        if resp.resp != con.Resp.OK:
            raise AssertionError(f"UART read failed: {resp}")
        return resp.words


def write_mem(bus: Bus, region, bank, index, values, inc=False):
    if isinstance(values, int):
        values = [values]
    bus.write(con.Reg.W_ADDR, con.mem_addr(region, bank, index))
    bus.write(con.Reg.W_DATA, values, inc=inc)


def read_mem(bus: Bus, region, bank, index, count=1, inc=False) -> list[int]:
    bus.write(con.Reg.W_ADDR, con.mem_addr(region, bank, index))
    return bus.read(con.Reg.W_DATA, length=count, inc=inc)


class TestResetValuesAndCaps(unittest.TestCase):
    def test_reset_register_values(self):
        dev = Emulator()
        bus = Bus(dev)

        self.assertEqual(bus.read(con.Reg.ID), [0x48554241])
        self.assertEqual(bus.read(con.Reg.VERSION), [0])
        self.assertEqual(
            bus.read(con.Reg.CAPS0, length=3, inc=True), list(con.Caps().to_regs())
        )
        self.assertEqual(bus.read(con.Reg.CTRL), [0])
        self.assertEqual(bus.read(con.Reg.STATUS), [0])

        zero_regs = [
            con.Reg.SCRATCH,
            con.Reg.SWEEPS,
            con.Reg.N,
            con.Reg.NUM_COLORS,
            con.Reg.LUT_SHIFT,
            con.Reg.SEED_IDX,
            con.Reg.W_ADDR,
            con.Reg.E_CUR,
            con.Reg.SWEEPS_DONE,
            con.Reg.SWEEP_TOTAL,
            con.Reg.FLIP_COUNT,
        ]
        for r in zero_regs:
            self.assertEqual(bus.read(r), [0], f"{r.name}")

        self.assertEqual(bus.read(con.Reg.BEST_E), [con.BEST_E_RESET])
        self.assertEqual(bus.read(con.Reg.BEST_SWEEP), [con.BEST_SWEEP_NONE])
        self.assertEqual(
            bus.read(con.Reg.BEST_STATE, length=con.BEST_STATE_WORDS, inc=True),
            [0] * con.BEST_STATE_WORDS,
        )
        self.assertEqual(
            read_mem(bus, con.Region.STATE, 0, 0, count=con.state_words(dev.caps.max_n), inc=False),
            [0] * con.state_words(dev.caps.max_n),
        )

    def test_custom_caps(self):
        caps = con.Caps(
            max_n=256, k=4, max_colors=8, max_deg=32, bank_rows=64, bank_edges=512, lut_depth=256
        )
        dev = Emulator(caps=caps)
        bus = Bus(dev)
        got = bus.read(con.Reg.CAPS0, length=3, inc=True)
        self.assertEqual(got, list(caps.to_regs()))
        self.assertEqual(con.Caps.from_regs(*got), caps)


class TestSimpleRegisters(unittest.TestCase):
    def test_scratch_and_direct_reg_api(self):
        dev = Emulator()
        bus = Bus(dev)
        bus.write(con.Reg.SCRATCH, 0xDEADBEEF)
        self.assertEqual(bus.read(con.Reg.SCRATCH), [0xDEADBEEF])
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 0xDEADBEEF)
        dev.reg_write(con.Reg.SCRATCH, -1)
        self.assertEqual(bus.read(con.Reg.SCRATCH), [0xFFFFFFFF])

        # Direct API ignores undefined / read-only writes and returns 0 on unknown reads.
        dev.reg_write(con.Reg.ID, 0)
        self.assertEqual(dev.reg_read(con.Reg.ID), con.ID)
        dev.reg_write(0x55, 123)
        self.assertEqual(dev.reg_read(0x55), 0)

    def test_lut_shift_stores_only_4_bits(self):
        dev = Emulator()
        bus = Bus(dev)
        for value, expected in ((0xFF, 0x0F), (0x10, 0x00), (0xA5, 0x05), (15, 15), (16, 0)):
            bus.write(con.Reg.LUT_SHIFT, value)
            self.assertEqual(bus.read(con.Reg.LUT_SHIFT), [expected])

    def test_e_cur_signed_32bit(self):
        dev = Emulator()
        bus = Bus(dev)
        bus.write(con.Reg.E_CUR, -12345)
        self.assertEqual(bus.read(con.Reg.E_CUR), [(-12345) & con.M32])
        bus.write(con.Reg.E_CUR, [(-987654321) & con.M32])
        self.assertEqual(bus.read(con.Reg.E_CUR), [(-987654321) & con.M32])

    def test_link_errs_counts_and_write_clears(self):
        dev = Emulator()
        bus = Bus(dev)
        self.assertEqual(bus.read(con.Reg.LINK_ERRS), [0])

        # CRC error increments LINK_ERRS.
        bad = bytearray(frames.encode_request(1, 0, con.Reg.ID, length=1))
        bad[-1] ^= 0x01
        dev.feed(bytes(bad))
        dev.read_tx(64)
        self.assertEqual(bus.read(con.Reg.LINK_ERRS), [1])

        # Timeout drop also increments LINK_ERRS.
        dev.feed(b"\xA5\x02", now=100.0)
        dev.feed(b"", now=100.021)
        self.assertEqual(bus.read(con.Reg.LINK_ERRS), [2])

        # Write clears (any value), read does not.
        bus.write(con.Reg.LINK_ERRS, 999)
        self.assertEqual(bus.read(con.Reg.LINK_ERRS), [0])

    def test_cycles_latch(self):
        dev = Emulator()
        dev._cycles = (5 << 32) | 0x12345678
        bus = Bus(dev)
        self.assertEqual(bus.read(con.Reg.CYCLES_HI), [0])  # latch starts at 0
        self.assertEqual(bus.read(con.Reg.CYCLES_LO), [0x12345678])
        dev._cycles = (9 << 32) | 7
        self.assertEqual(bus.read(con.Reg.CYCLES_HI), [5])  # still previous latch
        self.assertEqual(bus.read(con.Reg.CYCLES_LO), [7])
        self.assertEqual(bus.read(con.Reg.CYCLES_HI), [9])

    def test_read_only_via_direct_api_ignored(self):
        dev = Emulator()
        dev.reg_write(con.Reg.BEST_STATE, 5)
        dev.reg_write(con.Reg.BEST_E, 3)
        dev.reg_write(con.Reg.BEST_SWEEP, 7)
        self.assertEqual(dev.reg_read(con.Reg.BEST_STATE), 0)
        self.assertEqual(dev.reg_read(con.Reg.BEST_E), con.BEST_E_RESET)
        self.assertEqual(dev.reg_read(con.Reg.BEST_SWEEP), con.BEST_SWEEP_NONE)


class TestSeedRegister(unittest.TestCase):
    def test_reset_seeds_and_read_auto_increment(self):
        dev = Emulator()
        bus = Bus(dev)
        got = bus.read(con.Reg.SEED, length=dev.caps.k, inc=False)
        self.assertEqual(got, [con.reset_seed(u) for u in range(dev.caps.k)])
        self.assertEqual(bus.read(con.Reg.SEED_IDX), [dev.caps.k])

    def test_seed_write_and_zero_replacement(self):
        dev = Emulator()
        bus = Bus(dev)
        bus.write(con.Reg.SEED_IDX, 2)
        bus.write(con.Reg.SEED, 0x12345678)
        self.assertEqual(bus.read(con.Reg.SEED_IDX), [3])

        bus.write(con.Reg.SEED_IDX, 2)
        self.assertEqual(bus.read(con.Reg.SEED), [0x12345678])
        self.assertEqual(bus.read(con.Reg.SEED_IDX), [3])

        bus.write(con.Reg.SEED_IDX, 5)
        bus.write(con.Reg.SEED, 0)
        bus.write(con.Reg.SEED_IDX, 5)
        self.assertEqual(bus.read(con.Reg.SEED), [con.SEED_ZERO_REPLACEMENT])

    def test_seed_idx_out_of_range_sets_err_code_1_but_uart_ok(self):
        dev = Emulator()
        bus = Bus(dev)
        k = dev.caps.k

        bus.write(con.Reg.SEED_IDX, k)
        words = bus.read(con.Reg.SEED, length=3, inc=False)  # 3 reads at idx k, k+1, k+2
        self.assertEqual(words, [0, 0, 0])
        self.assertEqual(bus.read(con.Reg.SEED_IDX), [k + 3])
        status = bus.read(con.Reg.STATUS)[0]
        self.assertEqual(status & int(con.Status.ERR), int(con.Status.ERR))
        self.assertEqual(
            (status >> con.STATUS_ERR_SHIFT) & 0xFF, int(con.ErrCode.BAD_CONFIG)
        )

        # Write at SEED_IDX >= K is dropped, SEED_IDX still increments, UART says OK.
        bus.write(con.Reg.SEED_IDX, k)
        bus.write(con.Reg.SEED, 0xABCDEF01)
        self.assertEqual(bus.read(con.Reg.SEED_IDX), [k + 1])
        # Existing seeds are untouched.
        bus.write(con.Reg.SEED_IDX, 0)
        self.assertEqual(bus.read(con.Reg.SEED), [con.reset_seed(0)])

        # CLEAR_ERR clears both the ERR bit and the code.
        bus.write(con.Reg.CTRL, int(con.Ctrl.CLEAR_ERR))
        self.assertEqual(bus.read(con.Reg.STATUS), [0])


class TestMemoryWindow(unittest.TestCase):
    def test_region_masks_and_valid_bounds(self):
        dev = Emulator()
        caps = dev.caps
        bus = Bus(dev)

        # (region, mask, last valid index)
        cases = [
            (con.Region.ROWS, 0xFFFF03FF, caps.bank_rows - 1),
            (con.Region.OFFS, 0x00000FFF, caps.bank_rows),
            (con.Region.EDGES, 0x00FF03FF, caps.bank_edges - 1),
            (con.Region.CROW, 0x000001FF, caps.max_colors),
            (con.Region.LUT, 0xFFFFFFFF, caps.lut_depth // 2 - 1),
            (con.Region.STATE, 0xFFFFFFFF, con.state_words(caps.max_n) - 1),
        ]

        for region, mask, last_index in cases:
            bank = 0
            for idx in (0, last_index):
                write_mem(bus, region, bank, idx, 0xFFFFFFFF)
                self.assertEqual(
                    read_mem(bus, region, bank, idx), [0xFFFFFFFF & mask], f"region {region:#x} idx {idx}"
                )
                write_mem(bus, region, bank, idx, 0x12345678)
                self.assertEqual(
                    read_mem(bus, region, bank, idx), [0x12345678 & mask], f"region {region:#x} idx {idx}"
                )
            # Nothing failed so far: STATUS stays clean.
            self.assertEqual(bus.read(con.Reg.STATUS), [0])

    def test_w_addr_auto_increment_and_streaming(self):
        dev = Emulator()
        bus = Bus(dev)
        base = con.mem_addr(con.Region.LUT, 0, 100)

        bus.write(con.Reg.W_ADDR, base)
        bus.write(con.Reg.W_DATA, [0x11112222, 0x33334444, 0x55556666], inc=False)
        self.assertEqual(bus.read(con.Reg.W_ADDR), [base + 3])

        # Read back in chunks with INC_ADDR=0 on W_DATA (streaming).
        self.assertEqual(
            read_mem(bus, con.Region.LUT, 0, 100, count=2, inc=False),
            [0x11112222, 0x33334444],
        )
        self.assertEqual(bus.read(con.Reg.W_ADDR), [base + 2])

        # Last word individually (non-streaming default).
        self.assertEqual(bus.read(con.Reg.W_DATA), [0x55556666])
        self.assertEqual(bus.read(con.Reg.W_ADDR), [base + 3])

        # Streaming writes to W_DATA use INC_ADDR=0 (ADDR stays on W_DATA while W_ADDR advances).
        write_mem(bus, con.Region.LUT, 0, 200, [7, 8, 9], inc=False)
        self.assertEqual(read_mem(bus, con.Region.LUT, 0, 200, count=3, inc=False), [7, 8, 9])

    def test_w_addr_inc_frame_touching_w_addr_then_w_data(self):
        # INC_ADDR frame starting at W_ADDR (0x0E): word 0 writes W_ADDR, word 1 writes W_DATA.
        dev = Emulator()
        bus = Bus(dev)
        target = con.mem_addr(con.Region.LUT, 0, 77)
        bus.write(con.Reg.W_ADDR, [target, 0xCAFEBABE], inc=True)
        self.assertEqual(bus.read(con.Reg.W_ADDR), [target + 1])
        self.assertEqual(read_mem(bus, con.Region.LUT, 0, 77), [0xCAFEBABE])

    def test_bad_memory_addresses_drop_write_read_zero_set_err_2_and_increment(self):
        caps = con.Caps(k=2, max_colors=4, max_n=64, bank_rows=16, bank_edges=32, lut_depth=128)
        dev = Emulator(caps=caps)
        bus = Bus(dev)

        # Fill valid reference cells first.
        write_mem(bus, con.Region.LUT, 0, 5, 0xABCD)
        write_mem(bus, con.Region.ROWS, 0, 3, 0x12340005)  # bits within ROWS_MASK

        bad_addrs = [
            con.mem_addr(con.Region.ROWS, caps.k, 0),          # bank >= K
            con.mem_addr(con.Region.OFFS, caps.k, 0),
            con.mem_addr(con.Region.EDGES, 255, 0),
            con.mem_addr(con.Region.CROW, caps.k, 0),
            con.mem_addr(con.Region.ROWS, 0, caps.bank_rows),  # index == bank_rows
            con.mem_addr(con.Region.OFFS, 0, caps.bank_rows + 1),
            con.mem_addr(con.Region.EDGES, 0, caps.bank_edges),
            con.mem_addr(con.Region.CROW, 0, caps.max_colors + 1),
            con.mem_addr(con.Region.LUT, 1, 0),                # LUT bank must be 0
            con.mem_addr(con.Region.LUT, 0, caps.lut_depth // 2),
            con.mem_addr(con.Region.STATE, 2, 0),              # STATE bank must be 0
            con.mem_addr(con.Region.STATE, 0, con.state_words(caps.max_n)),
            con.mem_addr(0x04, 0, 0),                          # undefined region
            con.mem_addr(0x12, 0, 0),
            con.mem_addr(0xFF, 0, 0xFFFF),
        ]

        for wa in bad_addrs:
            dev.reg_write(con.Reg.CTRL, int(con.Ctrl.CLEAR_ERR))
            bus.write(con.Reg.W_ADDR, wa)
            bus.write(con.Reg.W_DATA, 0xDEADBEEF)  # OK over UART despite memory error
            self.assertEqual(bus.read(con.Reg.W_ADDR), [wa + 1])
            self.assertEqual(bus.read(con.Reg.W_DATA), [0])
            status = bus.read(con.Reg.STATUS)[0]
            self.assertEqual(status & int(con.Status.ERR), int(con.Status.ERR), hex(wa))
            self.assertEqual(
                (status >> con.STATUS_ERR_SHIFT) & 0xFF,
                int(con.ErrCode.BAD_MEM_ADDR),
            )

        # Existing valid words were not clobbered.
        self.assertEqual(read_mem(bus, con.Region.LUT, 0, 5), [0xABCD])
        self.assertEqual(read_mem(bus, con.Region.ROWS, 0, 3), [0x12340005])


class TestSoftResetAndCtrlOrder(unittest.TestCase):
    def test_soft_reset_resets_registers_and_keeps_memories(self):
        dev = Emulator()
        bus = Bus(dev)

        # Fill every memory region and change seeds and live state.
        write_mem(bus, con.Region.ROWS, 1, 0, 0x00010002)
        write_mem(bus, con.Region.OFFS, 1, 0, 0x33)
        write_mem(bus, con.Region.EDGES, 1, 0, 0x00550001)
        write_mem(bus, con.Region.CROW, 1, 0, 0x007)
        write_mem(bus, con.Region.LUT, 0, 0, 0x11112222)
        write_mem(bus, con.Region.STATE, 0, 0, 0xFFFFFFFF)

        bus.write(con.Reg.SEED_IDX, 0)
        bus.write(con.Reg.SEED, 0x11111111)
        bus.write(con.Reg.SCRATCH, 0x5555)
        bus.write(con.Reg.SWEEPS, 17)
        bus.write(con.Reg.N, 8)
        bus.write(con.Reg.NUM_COLORS, 2)
        bus.write(con.Reg.LUT_SHIFT, 3)
        bus.write(con.Reg.E_CUR, -50)
        bus.write(con.Reg.W_ADDR, 0x1234)
        bus.write(con.Reg.SWEEP_TOTAL, 9)
        bus.write(con.Reg.FLIP_COUNT, 12)
        bus.write(con.Reg.CTRL, int(con.Ctrl.CLEAR_BEST))
        # Cause an error so STATUS.ERR is set before SOFT_RESET.
        bus.write(con.Reg.SEED_IDX, dev.caps.k + 5)
        bus.read(con.Reg.SEED)
        self.assertNotEqual(bus.read(con.Reg.STATUS)[0], 0)
        bus.write(con.Reg.SEED_IDX, 99)  # non-zero SEED_IDX before reset

        # Execute SOFT_RESET through UART (with CLEAR_BEST set at the same time to
        # verify SOFT_RESET runs BEFORE CLEAR_BEST: E_CUR becomes 0 -> BEST_E = 0).
        bus.write(con.Reg.CTRL, int(con.Ctrl.SOFT_RESET) | int(con.Ctrl.CLEAR_BEST), seq=42)

        self.assertEqual(bus.read(con.Reg.SCRATCH), [0])
        self.assertEqual(bus.read(con.Reg.SWEEPS), [0])
        self.assertEqual(bus.read(con.Reg.N), [0])
        self.assertEqual(bus.read(con.Reg.NUM_COLORS), [0])
        self.assertEqual(bus.read(con.Reg.LUT_SHIFT), [0])
        self.assertEqual(bus.read(con.Reg.W_ADDR), [0])
        self.assertEqual(bus.read(con.Reg.E_CUR), [0])
        self.assertEqual(bus.read(con.Reg.SWEEPS_DONE), [0])
        self.assertEqual(bus.read(con.Reg.SWEEP_TOTAL), [0])
        self.assertEqual(bus.read(con.Reg.FLIP_COUNT), [0])
        self.assertEqual(bus.read(con.Reg.STATUS), [0])
        self.assertEqual(bus.read(con.Reg.BEST_E), [0])  # CLEAR_BEST after SOFT_RESET (E_CUR = 0)
        self.assertEqual(bus.read(con.Reg.BEST_SWEEP), [con.BEST_SWEEP_NONE])

        # Spin state and BEST_STATE are 0.
        self.assertEqual(read_mem(bus, con.Region.STATE, 0, 0, count=4, inc=False), [0, 0, 0, 0])
        self.assertEqual(bus.read(con.Reg.BEST_STATE, length=4, inc=True), [0, 0, 0, 0])

        # Generators back to reset_seed(u); SEED_IDX was reset to 0.
        bus.write(con.Reg.SEED_IDX, 0)
        self.assertEqual(bus.read(con.Reg.SEED), [con.reset_seed(0)])
        bus.write(con.Reg.SEED_IDX, 1)
        self.assertEqual(bus.read(con.Reg.SEED), [con.reset_seed(1)])

        # Memories kept.
        self.assertEqual(read_mem(bus, con.Region.ROWS, 1, 0), [0x00010002])
        self.assertEqual(read_mem(bus, con.Region.OFFS, 1, 0), [0x33])
        self.assertEqual(read_mem(bus, con.Region.EDGES, 1, 0), [0x00550001])
        self.assertEqual(read_mem(bus, con.Region.CROW, 1, 0), [0x007])
        self.assertEqual(read_mem(bus, con.Region.LUT, 0, 0), [0x11112222])

        # SOFT_RESET clears the previous-write SEQ record.
        # Reset W_ADDR via direct API (does not touch UART dedup state).
        dev.reg_write(con.Reg.SCRATCH, 0x7777)
        bus.write(con.Reg.CTRL, int(con.Ctrl.SOFT_RESET), seq=42)  # same SEQ 42 again -> executes
        self.assertEqual(bus.read(con.Reg.SCRATCH), [0])

    def test_soft_reset_alone_sets_best_e_to_reset_not_clear_best(self):
        dev = Emulator()
        bus = Bus(dev)
        bus.write(con.Reg.E_CUR, 42)
        bus.write(con.Reg.CTRL, int(con.Ctrl.CLEAR_BEST))
        self.assertEqual(bus.read(con.Reg.BEST_E), [42])

        bus.write(con.Reg.CTRL, int(con.Ctrl.SOFT_RESET))
        self.assertEqual(bus.read(con.Reg.BEST_E), [con.BEST_E_RESET])
        self.assertEqual(bus.read(con.Reg.BEST_SWEEP), [con.BEST_SWEEP_NONE])


if __name__ == "__main__":
    unittest.main()
