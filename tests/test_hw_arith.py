import unittest

from tools.hw.arithmetic import (
    lut_address,
    make_lut,
    pack_lut,
    pack_spins,
    pick_shift,
    rand15,
    to_signed,
    to_unsigned,
    unpack_lut,
    unpack_spins,
    xorshift32,
)


class TestArith(unittest.TestCase):
    def test_xorshift_golden(self):
        x, out = 1, []
        for _ in range(5):
            x = xorshift32(x)
            out.append(x)
        self.assertEqual(out, [0x00042021, 0x04080601, 0x9DCCA8C5, 0x1255994F, 0x8EF917D1])

    def test_rand15(self):
        self.assertEqual(rand15(0xFFFFFFFF), 0x7FFF)
        self.assertEqual(rand15(0x0001FFFF), 0)

    def test_lut_golden(self):
        self.assertEqual(
            make_lut(0.5, 0)[252:261],
            [589, 1554, 3906, 8813, 16384, 23955, 28862, 31214, 32179],
        )

    def test_lut_bounds(self):
        lut = make_lut(4.0, 3)
        self.assertEqual(len(lut), 512)
        self.assertEqual((lut[0], lut[-1]), (0, 32768))

    def test_lut_address(self):
        self.assertEqual(lut_address(0, 0), 256)
        self.assertEqual(lut_address(-1, 0), 255)
        self.assertEqual(lut_address(-1, 4), 255)  # floor shift
        self.assertEqual(lut_address(10_000, 0), 511)
        self.assertEqual(lut_address(-10_000, 0), 0)

    def test_lut_pack_roundtrip(self):
        lut = make_lut(1.0, 0)
        words = pack_lut(lut)
        self.assertEqual(len(words), 256)
        self.assertEqual(words[0], lut[0] | lut[1] << 16)
        self.assertEqual(unpack_lut(words), lut)

    def test_signed(self):
        self.assertEqual(to_signed(0xFF, 8), -1)
        self.assertEqual(to_signed(0x7F, 8), 127)
        self.assertEqual(to_unsigned(-3, 32), 0xFFFFFFFD)

    def test_spins_roundtrip(self):
        state = [1, -1, -1, 1] * 9  # 36 spins, two words
        words = pack_spins(state)
        self.assertEqual(words[0] & 0xF, 0b1001)
        self.assertEqual(unpack_spins(words, 36), state)

    def test_pick_shift(self):
        self.assertEqual(pick_shift(200, 0.5), 0)
        self.assertGreater(pick_shift(100_000, 0.001), 0)


if __name__ == "__main__":
    unittest.main()
