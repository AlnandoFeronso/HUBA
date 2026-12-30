"""Constants of hardware contract v0 (docs/03-hardware-contract.md).

Every other module imports addresses, codes and limits from here; nothing else
hard-codes them.
"""

from dataclasses import dataclass
from enum import IntEnum, IntFlag

M32 = 0xFFFFFFFF

ID = 0x48554241  # ASCII "HUBA"
VERSION_MAJOR, VERSION_MINOR = 0, 0

# UART frames
SYNC_REQ, SYNC_RESP = 0xA5, 0x5A
CMD_WRITE, CMD_INC = 0x01, 0x02  # bits of the CMD byte; bits 7:2 must be 0
MAX_LEN = 255  # words per frame
FRAME_TIMEOUT_S = 0.020  # gap inside a frame after which the FPGA drops it

# Arithmetic
SEED_ZERO_REPLACEMENT = 0x9E3779B9  # stored when 0 is written to SEED
R_SHIFT = 17  # r = x >> 17, 15 random bits
T_ONE = 32768  # threshold meaning "always +1"
LUT_HALF = 256  # address = clamp(I >> shift, -256, 255) + 256

# Reset values
BEST_E_RESET = 0x7FFFFFFF
BEST_SWEEP_NONE = 0xFFFFFFFF  # best is the state at CLEAR_BEST


class Reg(IntEnum):
    """Register addresses, docs/03-hardware-contract.md section 6."""

    ID = 0x00
    VERSION = 0x01
    CAPS0 = 0x02
    CAPS1 = 0x03
    CAPS2 = 0x04
    SCRATCH = 0x05
    CTRL = 0x06
    STATUS = 0x07
    SWEEPS = 0x08
    N = 0x09
    NUM_COLORS = 0x0A
    LUT_SHIFT = 0x0B
    SEED_IDX = 0x0C
    SEED = 0x0D
    W_ADDR = 0x0E
    W_DATA = 0x0F
    E_CUR = 0x10
    BEST_E = 0x11
    BEST_SWEEP = 0x12
    SWEEPS_DONE = 0x13
    SWEEP_TOTAL = 0x14
    FLIP_COUNT = 0x15
    CYCLES_LO = 0x16
    CYCLES_HI = 0x17
    LINK_ERRS = 0x18
    BEST_STATE = 0x80  # first of BEST_STATE_WORDS words


BEST_STATE_WORDS = 32  # 0x80..0x9F, enough for MAX_N = 1024


class Ctrl(IntFlag):
    """CTRL bits. In one write they act in the order SOFT_RESET, CLEAR_ERR, CLEAR_BEST, START."""

    START = 1
    STOP = 2
    CLEAR_BEST = 4
    SOFT_RESET = 8
    CLEAR_ERR = 16


class Status(IntFlag):
    """STATUS bits 3:0. The error code sits in bits 15:8, see ErrCode."""

    BUSY = 1
    DONE = 2
    ERR = 4
    STOPPED = 8


STATUS_ERR_SHIFT = 8


class ErrCode(IntEnum):
    NONE = 0
    BAD_CONFIG = 1
    BAD_MEM_ADDR = 2


class Resp(IntEnum):
    OK = 0
    ERR_CRC = 1
    ERR_CMD = 2
    ERR_ADDR = 3
    ERR_BUSY = 4


class Region(IntEnum):
    """Memory regions behind W_ADDR / W_DATA."""

    ROWS = 0x00
    OFFS = 0x01
    EDGES = 0x02
    CROW = 0x03
    LUT = 0x10
    STATE = 0x11


BANK_REGIONS = frozenset(
    {Region.ROWS, Region.OFFS, Region.EDGES, Region.CROW}
)  # bank = unit
GLOBAL_REGIONS = frozenset({Region.LUT, Region.STATE})  # bank must be 0

READ_ONLY = frozenset(
    {
        Reg.ID,
        Reg.VERSION,
        Reg.CAPS0,
        Reg.CAPS1,
        Reg.CAPS2,
        Reg.STATUS,
        Reg.BEST_E,
        Reg.BEST_SWEEP,
        Reg.SWEEPS_DONE,
        Reg.CYCLES_LO,
        Reg.CYCLES_HI,
    }
)  # plus the whole BEST_STATE range, see is_read_only
WRITE_ONLY = frozenset({Reg.CTRL})  # reads as 0
WRITE_WHILE_BUSY = frozenset({Reg.CTRL})  # only STOP and SOFT_RESET act


def is_register(addr: int) -> bool:
    """True if addr is a defined register, including every BEST_STATE word."""
    return (
        addr in Reg._value2member_map_
        or Reg.BEST_STATE <= addr < Reg.BEST_STATE + BEST_STATE_WORDS
    )


def is_read_only(addr: int) -> bool:
    return (
        addr in READ_ONLY or Reg.BEST_STATE <= addr < Reg.BEST_STATE + BEST_STATE_WORDS
    )


@dataclass(frozen=True)
class Caps:
    """Device limits, reported in CAPS0..2. Defaults are the v0 bitstream."""

    max_n: int = 1024
    k: int = 8
    max_colors: int = 32
    max_deg: int = 255
    bank_rows: int = 256
    bank_edges: int = 2048
    lut_depth: int = 512

    def to_regs(self) -> tuple[int, int, int]:
        caps0 = self.max_n | self.k << 16 | self.max_colors << 24
        caps1 = self.bank_edges | self.bank_rows << 16
        caps2 = self.lut_depth | self.max_deg << 16
        return caps0, caps1, caps2

    @classmethod
    def from_regs(cls, caps0: int, caps1: int, caps2: int) -> "Caps":
        return cls(
            max_n=caps0 & 0xFFFF,
            k=(caps0 >> 16) & 0xFF,
            max_colors=(caps0 >> 24) & 0xFF,
            bank_edges=caps1 & 0xFFFF,
            bank_rows=(caps1 >> 16) & 0xFFFF,
            lut_depth=caps2 & 0xFFFF,
            max_deg=(caps2 >> 16) & 0xFF,
        )


def mem_addr(region: int, bank: int, index: int) -> int:
    """W_ADDR value: [31:24] region | [23:16] bank | [15:0] index."""
    if not 0 <= region <= 0xFF:
        raise ValueError(f"region {region} does not fit in 8 bits")
    if not 0 <= bank <= 0xFF:
        raise ValueError(f"bank {bank} does not fit in 8 bits")
    if not 0 <= index <= 0xFFFF:
        raise ValueError(f"index {index} does not fit in 16 bits")
    return region << 24 | bank << 16 | index


def split_mem_addr(addr: int) -> tuple[int, int, int]:
    """Inverse of mem_addr: (region, bank, index). Does not check the region exists."""
    return (addr >> 24) & 0xFF, (addr >> 16) & 0xFF, addr & 0xFFFF


def reset_seed(unit: int) -> int:
    """PRNG state of a unit after reset. Never 0."""
    return (SEED_ZERO_REPLACEMENT * (unit + 1)) & M32


def state_words(n: int) -> int:
    """32-bit words needed for n packed spins."""
    return (n + 31) // 32
