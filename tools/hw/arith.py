import math

from tools.hw.contract import M32


# very simple PRNG
def xorshift32(x) -> int:
    x ^= (x << 13) & M32
    x ^= x >> 17
    x ^= x << 5 & M32
    return x


def to_signed(value: int, bits: int) -> int:
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def to_unsigned(value: int, bits: int) -> int:
    return value & ((1 << bits) - 1)


# yeah so we do this to be sure that fpor big I values we shrink them to fit to FPGA
def lut_address(I: int, shift: int) -> int:
    return min(max(I >> shift, -256), 255) + 256


def lut_entry(beta: float, id: int, shift: int) -> int:
    rel_i = (id - 256) * 2**shift + (2**shift - 1) / 2
    return min(
        max(math.floor((2**15) * (1 + math.tanh(beta * rel_i)) / 2 + 0.5), 0), 2**15
    )


def make_lut(beta: float, shift: int, depth: int = 512) -> list[int]:
    return [lut_entry(beta, i, shift) for i in range(depth)]


def pack_lut(lut: list[int]) -> list[int]:
    return [(lut[2 * i]) + (lut[2 * i + 1] << 16) for i in range(len(lut) // 2)]


def unpack_lut(lut: list[int]) -> list[int]:
    res = []
    for el in lut:
        first = el & 0xFFFF
        second = el >> 16
        res.append(first)
        res.append(second)
    return res


def pick_shift(i_max: int, beta: float) -> int:
    for i in range(15):
        if i_max >> i <= 255:
            return i
        lut = make_lut(beta, i)
        if lut[0] == 0 and lut[-1] == 2**15:
            return i

    return 15


def pack_spins(state: list[int]) -> list[int]:
    words = [0] * ((len(state) + 31) // 32)
    for i, s in enumerate(state):
        if s == 1:
            words[i // 32] |= 1 << (i % 32)
    return words


def unpack_spins(words: list[int], n: int) -> list[int]:
    return [1 if (words[i // 32] >> (i % 32)) & 1 else -1 for i in range(n)]


def rand15(x: int) -> int:
    """Random number r = x >> 17, 0 ... 32767."""
    return x >> 17
