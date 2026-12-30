from dataclasses import dataclass, field
from enum import IntEnum, IntFlag
import binascii


MAX_N = 1024
K = 8
MAX_COLORS = 32
MAX_DEG = 255
BANK_ROWS = 256
BANK_EDGES = 2048
LUT_DEPTH = 512


UART_RESP_OK = 0x00
UART_RESP_BAD_CRC = 0x01
UART_RESP_BAD_CMD = 0x02
UART_RESP_BAD_ADDR = 0x03
UART_RESP_BUSY = 0x04


@dataclass
class ProblemPackage:
    # uint16
    n: int = 0
    num_colors: int = 0

    offsets: list[int] = field(default_factory=list)    # uint32
    neighbours: list[int] = field(default_factory=list) # uint16
    weights: list[int] = field(default_factory=list)    # int8
    h: list[int] = field(default_factory=list)          # int16
    colour: list[int] = field(default_factory=list)     # uint8

    # PC only
    scale: float = 0.0
    offset: float = 0.0


@dataclass
class DeviceImage:
    ROWS: list[int] = field(default_factory=list)
    OFFS: list[int] = field(default_factory=list)
    EDGES: list[int] = field(default_factory=list)
    CROW: list[int] = field(default_factory=list)


class CTRLState(IntFlag):
    START = 1 << 0
    STOP = 1 << 1
    CLEAR_BEST = 1 << 2
    SOFT_RESET = 1 << 3
    CLEAR_ERR = 1 << 4


class StatusRegister(IntFlag):
    BUSY = 1 << 0
    DONE = 1 << 1
    ERR = 1 << 2
    STOPPED = 1 << 3


class DeviceError(IntEnum):
    NONE = 0
    BAD_CONFIG = 1
    BAD_MEMORY_ADDRESS = 2


class Response(IntEnum):
    Ok = 0x00
    BadCrc = 0x01
    BadCmdOrLen = 0x02
    BadRegOrWriteToReadOnly = 0x03
    Busy = 0x04


@dataclass
class UARTLinkRequest:
    SEQ: int
    CMD: int
    ADDR: int
    LEN: int
    WRITE: bool
    INC_ADDR: bool
    DATA: bytes | None = None


@dataclass
class UARTLinkResponse:
    SEQ: int
    RESP: Response
    LEN: int
    DATA: bytes | None = None

    def build_frame(self) -> bytes:
        if not 0 <= self.SEQ <= 0xFF:
            raise ValueError("SEQ must fit in uint8")

        if not 0 <= self.LEN <= 0xFF:
            raise ValueError("LEN must fit in uint8")

        if self.DATA is None:
            if self.LEN != 0:
                raise ValueError("Missing response data")
        elif len(self.DATA) != self.LEN * 4:
            raise ValueError("Response data length must equal LEN * 4")

        frame = bytearray([
            0x5A,
            self.SEQ,
            int(self.RESP),
            self.LEN
        ])

        if self.DATA is not None:
            frame.extend(self.DATA)

        crc = binascii.crc_hqx(frame[1:], 0xFFFF)
        frame.extend(crc.to_bytes(2, byteorder="little"))

        return bytes(frame)

@dataclass
class Memory:
    ROWS: list[int] = field(default_factory=list)
    OFFS: list[int] = field(default_factory=list)
    EDGES: list[int] = field(default_factory=list)
    CROW: list[int] = field(default_factory=list)
    LUT: list[int] = field(default_factory=list)
    STATE: list[int] = field(default_factory=list)


@dataclass
class Registers:
    ID: int = 0x48554241
    VERSION: int = 0x0000

    CAPS0: int = (MAX_COLORS << 24) | (K << 16) | MAX_N
    CAPS1: int = (BANK_ROWS << 16) | BANK_EDGES
    CAPS2: int = (MAX_DEG << 16) | LUT_DEPTH

    SCRATCH: int = 0
    CTRL: int = 0
    STATUS: int = 0

    SWEEPS: int = 0
    N: int = 0
    NUM_COLORS: int = 0
    LUT_SHIFT: int = 0

    SEED_IDX: int = 0
    W_ADDR: int = 0

    E_CUR: int = 0
    BEST_E: int = 0x7FFFFFFF
    BEST_SWEEP: int = 0xFFFFFFFF

    SWEEPS_DONE: int = 0
    SWEEP_TOTAL: int = 0
    FLIP_COUNT: int = 0

    CYCLES_LO: int = 0
    CYCLES_HI: int = 0

    LINK_ERRS: int = 0

    BEST_STATE: list[int] = field(default_factory=lambda: [0] * 32)
