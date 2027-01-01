import unittest
from itertools import product

from tools.hw.arithmetic import lut_address, make_lut, rand15, xorshift32
from tools.hw.contract import (
    BANK_REGIONS,
    BEST_E_RESET,
    BEST_SWEEP_NONE,
    CMD_INC,
    CMD_WRITE,
    FRAME_TIMEOUT_S,
    GLOBAL_REGIONS,
    ID,
    LUT_HALF,
    MAX_LEN,
    R_SHIFT,
    STATUS_ERR_SHIFT,
    SYNC_REQ,
    SYNC_RESP,
    T_ONE,
    VERSION_MAJOR,
    VERSION_MINOR,
    WRITE_ONLY,
    WRITE_WHILE_BUSY,
    Caps,
    Ctrl,
    ErrCode,
    Reg,
    Region,
    Resp,
    Status,
    is_read_only,
    is_register,
    mem_addr,
    reset_seed,
    split_mem_addr,
    state_words,
)

# These addresses repeat the ones in contract.py on purpose. A test that imports them
# from contract.py would compare the module with itself.
READ_ONLY_REGISTERS = {
    "ID": 0x00,
    "VERSION": 0x01,
    "CAPS0": 0x02,
    "CAPS1": 0x03,
    "CAPS2": 0x04,
    "STATUS": 0x07,
    "BEST_E": 0x11,
    "BEST_SWEEP": 0x12,
    "SWEEPS_DONE": 0x13,
    "CYCLES_LO": 0x16,
    "CYCLES_HI": 0x17,
    "BEST_STATE": 0x80,
}
WRITABLE_REGISTERS = {
    "SCRATCH": 0x05,
    "CTRL": 0x06,
    "SWEEPS": 0x08,
    "N": 0x09,
    "NUM_COLORS": 0x0A,
    "LUT_SHIFT": 0x0B,
    "SEED_IDX": 0x0C,
    "SEED": 0x0D,
    "W_ADDR": 0x0E,
    "W_DATA": 0x0F,
    "E_CUR": 0x10,
    "SWEEP_TOTAL": 0x14,
    "FLIP_COUNT": 0x15,
    "LINK_ERRS": 0x18,
}
BEST_STATE_ADDRESSES = range(0x80, 0xA0)  # BEST_STATE has 32 read-only words


class TestMemAddr(unittest.TestCase):
    def test_roundtrip(self):
        for region, bank, index in product(Region, (0, 7, 0xFF), (0, 1, 0xFFFF)):
            with self.subTest(region=region, bank=bank, index=index):
                addr = mem_addr(region, bank, index)
                self.assertEqual(split_mem_addr(addr), (region, bank, index))

    def test_bit_positions(self):
        self.assertEqual(mem_addr(Region.EDGES, 0x07, 0x0123), 0x02070123)

    def test_out_of_range_raises_value_error(self):
        for region, bank, index in [
            (-1, 0, 0),
            (0x100, 0, 0),
            (0, -1, 0),
            (0, 0x100, 0),
            (0, 0, -1),
            (0, 0, 0x10000),
        ]:
            with self.subTest(region=region, bank=bank, index=index):
                with self.assertRaises(ValueError):
                    mem_addr(region, bank, index)


class TestCaps(unittest.TestCase):
    def test_roundtrip(self):
        # Every value differs from the default. If from_regs skips a field, that field
        # gets its default value and the comparison fails. Every value also has its
        # highest and lowest bits set, so a mask that drops either bit fails too.
        non_default = Caps(
            max_n=0xFFFF,
            k=0xFD,
            max_colors=0xFB,
            max_deg=0xF7,
            bank_rows=0xFFFD,
            bank_edges=0xFFFB,
            lut_depth=0xFFF7,
        )
        for caps in (Caps(), non_default):
            with self.subTest(caps=caps):
                self.assertEqual(Caps.from_regs(*caps.to_regs()), caps)

    def test_default_register_values(self):
        caps0, caps1, caps2 = Caps().to_regs()
        self.assertEqual(caps0, 0x20_08_0400)  # MAX_COLORS = 32, K = 8, MAX_N = 1024
        self.assertEqual(caps1, 0x0100_0800)  # BANK_ROWS = 256, BANK_EDGES = 2048
        self.assertEqual(caps2, 0x00_FF_0200)  # MAX_DEG = 255, LUT_DEPTH = 512


class TestRegisters(unittest.TestCase):
    def test_names_and_addresses(self):
        registers = {**READ_ONLY_REGISTERS, **WRITABLE_REGISTERS}
        self.assertEqual(dict(Reg.__members__), registers)

    def test_is_register(self):
        register_addresses = {
            *READ_ONLY_REGISTERS.values(),
            *WRITABLE_REGISTERS.values(),
            *BEST_STATE_ADDRESSES,
        }
        for addr in range(0x100):
            with self.subTest(addr=hex(addr)):
                self.assertEqual(is_register(addr), addr in register_addresses)

    def test_is_read_only(self):
        read_only_addresses = {*READ_ONLY_REGISTERS.values(), *BEST_STATE_ADDRESSES}
        for addr in range(0x100):
            with self.subTest(addr=hex(addr)):
                self.assertEqual(is_read_only(addr), addr in read_only_addresses)

    def test_write_only(self):
        self.assertEqual(WRITE_ONLY, {Reg.CTRL})

    def test_write_while_busy(self):
        self.assertEqual(WRITE_WHILE_BUSY, {Reg.CTRL})


class TestRegions(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(
            dict(Region.__members__),
            {
                "ROWS": 0x00,
                "OFFS": 0x01,
                "EDGES": 0x02,
                "CROW": 0x03,
                "LUT": 0x10,
                "STATE": 0x11,
            },
        )

    def test_groups(self):
        self.assertEqual(
            BANK_REGIONS, {Region.ROWS, Region.OFFS, Region.EDGES, Region.CROW}
        )
        self.assertEqual(GLOBAL_REGIONS, {Region.LUT, Region.STATE})


class TestBitsAndCodes(unittest.TestCase):
    def test_ctrl_bits(self):
        self.assertEqual(
            dict(Ctrl.__members__),
            {"START": 1, "STOP": 2, "CLEAR_BEST": 4, "SOFT_RESET": 8, "CLEAR_ERR": 16},
        )

    def test_status_bits(self):
        self.assertEqual(
            dict(Status.__members__),
            {"BUSY": 1, "DONE": 2, "ERR": 4, "STOPPED": 8},
        )
        self.assertEqual(STATUS_ERR_SHIFT, 8)

    def test_error_codes(self):
        self.assertEqual(
            dict(ErrCode.__members__),
            {"NONE": 0, "BAD_CONFIG": 1, "BAD_MEM_ADDR": 2},
        )

    def test_response_codes(self):
        self.assertEqual(
            dict(Resp.__members__),
            {"OK": 0, "ERR_CRC": 1, "ERR_CMD": 2, "ERR_ADDR": 3, "ERR_BUSY": 4},
        )


class TestDeviceId(unittest.TestCase):
    def test_id_spells_huba(self):
        self.assertEqual(ID.to_bytes(4, "big"), b"HUBA")

    def test_version(self):
        self.assertEqual((VERSION_MAJOR, VERSION_MINOR), (0, 0))


class TestUartConstants(unittest.TestCase):
    def test_sync_bytes(self):
        self.assertEqual((SYNC_REQ, SYNC_RESP), (0xA5, 0x5A))

    def test_command_bits(self):
        self.assertEqual((CMD_WRITE, CMD_INC), (1, 2))

    def test_frame_limits(self):
        self.assertEqual(MAX_LEN, 255)
        self.assertEqual(FRAME_TIMEOUT_S, 0.020)


class TestArithmeticConstants(unittest.TestCase):
    # arithmetic.py does not import these constants. It has its own copies of the
    # numbers, and these tests fail if the two differ.
    def test_random_number_shift(self):
        self.assertEqual(rand15(0xFFFFFFFF), 0xFFFFFFFF >> R_SHIFT)

    def test_highest_threshold(self):
        self.assertEqual(make_lut(4.0, 3)[-1], T_ONE)

    def test_lut_middle(self):
        self.assertEqual(lut_address(0, 0), LUT_HALF)
        self.assertEqual(Caps().lut_depth, 2 * LUT_HALF)


class TestBestValues(unittest.TestCase):
    def test_energy_after_reset(self):
        self.assertEqual(BEST_E_RESET, 0x7FFFFFFF)

    def test_sweep_of_start_state(self):
        self.assertEqual(BEST_SWEEP_NONE, 0xFFFFFFFF)


class TestResetSeed(unittest.TestCase):
    def test_first_random_numbers(self):
        # Units 0, 1 and 2 draw these numbers first in the AND gate example of the
        # hardware contract.
        first = [rand15(xorshift32(reset_seed(unit))) for unit in range(3)]
        self.assertEqual(first, [10374, 20748, 31665])


class TestStateWords(unittest.TestCase):
    def test_rounds_up_to_whole_words(self):
        for spins, words in [(1, 1), (32, 1), (33, 2), (1024, 32)]:
            with self.subTest(spins=spins):
                self.assertEqual(state_words(spins), words)


if __name__ == "__main__":
    unittest.main()
