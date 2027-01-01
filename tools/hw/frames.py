# UART frames
# Overengineered and a little bit paranoid code used during emulator development
# Also added because it was mentioned in docs

import binascii
from dataclasses import dataclass, field

try:
    from tools.hw.contract import (CMD_INC, CMD_WRITE, MAX_LEN, M32, SYNC_REQ, SYNC_RESP, Resp)
except ModuleNotFoundError:
    from contract import (CMD_INC, CMD_WRITE, MAX_LEN, M32, SYNC_REQ, SYNC_RESP, Resp)

CMD_ALLOWED_BITS = CMD_WRITE | CMD_INC  # bits 7:2 of CMD must be 0
REQ_FIXED_LEN = 7
RESP_FIXED_LEN = 6


class FrameError(ValueError):
    # Self-explanatory
    # Nice error that is rasied when something with frames goes wrong
    pass


@dataclass
class Request:
    seq: int
    cmd: int
    addr: int
    length: int
    words: list[int] = field(default_factory=list)

    @property
    def write(self) -> bool:
        return bool(self.cmd & CMD_WRITE)

    @property
    def inc_addr(self) -> bool:
        return bool(self.cmd & CMD_INC)

    @property
    def data(self) -> bytes:
        return _pack_words(self.words)


@dataclass
class Response:
    seq: int
    resp: Resp | int
    words: list[int] = field(default_factory=list)

    @property
    def length(self) -> int:
        return len(self.words)

    @property
    def data(self) -> bytes:
        return _pack_words(self.words)


def crc16(data: bytes | bytearray | memoryview) -> int:
    # from docs
    return binascii.crc_hqx(bytes(data), 0xFFFF)

# todo maybe move to arithmetic.py?
def _check_u8(value: int, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 0xFF:
        raise ValueError(f"{name} must fit in uint8, got {value!r}")


def _pack_words(words: list[int]) -> bytes:
    out = bytearray()
    for w in words:
        out.extend((w & M32).to_bytes(4, byteorder="little"))
    return bytes(out)


def _unpack_words(data: bytes) -> list[int]:
    return [int.from_bytes(data[4 * i:4 * i + 4], byteorder="little") for i in range(len(data) // 4)]


def encode_request(seq: int, cmd: int, addr: int, words: list[int] | tuple[int, ...] | None = None, length: int | None = None) -> bytes:
    _check_u8(seq, "SEQ")
    _check_u8(cmd, "CMD")
    _check_u8(addr, "ADDR")

    is_write = bool(cmd & CMD_WRITE)
    if is_write:
        if words is None:
            if length is None:
                raise ValueError("write request needs words or length")
            _check_u8(length, "LEN")
            words = [0] * length
        else:
            words = list(words)
            if length is None:
                length = len(words)
            elif len(words) != length:
                raise ValueError("words length does not match LEN")
    else:
        if words is not None and len(words) != 0:
            raise ValueError("read request cannot carry data words")
        if length is None:
            length = 1

    _check_u8(length, "LEN")

    frame = bytearray([SYNC_REQ, seq, cmd, addr, length])
    if is_write and words is not None:
        frame.extend(_pack_words(words))
    crc = crc16(frame[1:])
    frame.extend(crc.to_bytes(2, byteorder="little"))
    return bytes(frame)


def encode_response(seq: int, resp: Resp | int, words: list[int] | tuple[int, ...] = ()) -> bytes:
    _check_u8(seq, "SEQ")
    _check_u8(int(resp), "RESP")
    words = list(words)
    if len(words) > MAX_LEN:
        raise ValueError(f"too many response words: {len(words)} > {MAX_LEN}")
    length = len(words)

    frame = bytearray([SYNC_RESP, seq, int(resp), length])
    if words:
        frame.extend(_pack_words(words))
    crc = crc16(frame[1:])
    frame.extend(crc.to_bytes(2, byteorder="little"))
    return bytes(frame)


def response_length(header: bytes | bytearray | memoryview) -> int:
    header = bytes(header)
    if len(header) < 4:
        raise FrameError("need at least 4 bytes of response header")
    if header[0] != SYNC_RESP:
        raise FrameError(f"bad response sync byte: 0x{header[0]:02X}")
    return RESP_FIXED_LEN + header[3] * 4


def decode_request(frame: bytes | bytearray | memoryview) -> Request:
    frame = bytes(frame)
    if len(frame) < REQ_FIXED_LEN:
        raise FrameError("request frame too short")
    if frame[0] != SYNC_REQ:
        raise FrameError(f"bad request sync byte: 0x{frame[0]:02X}")

    seq, cmd, addr, length = frame[1], frame[2], frame[3], frame[4]
    if (cmd & ~CMD_ALLOWED_BITS) or length == 0 or length > MAX_LEN:
        raise FrameError(f"bad CMD (0x{cmd:02X}) or LEN ({length})")

    expected_len = REQ_FIXED_LEN + (length * 4 if (cmd & CMD_WRITE) else 0)
    if len(frame) != expected_len:
        raise FrameError(f"request length {len(frame)} != expected {expected_len}")

    expected_crc = crc16(frame[1:-2])
    received_crc = int.from_bytes(frame[-2:], byteorder="little")
    if expected_crc != received_crc:
        raise FrameError(f"bad CRC: 0x{received_crc:04X} != 0x{expected_crc:04X}")

    words = _unpack_words(frame[5:-2]) if (cmd & CMD_WRITE) else []
    return Request(seq=seq, cmd=cmd, addr=addr, length=length, words=words)


def decode_response(frame: bytes | bytearray | memoryview) -> Response:
    frame = bytes(frame)
    if len(frame) < RESP_FIXED_LEN:
        raise FrameError("response frame too short")
    if frame[0] != SYNC_RESP:
        raise FrameError(f"bad response sync byte: 0x{frame[0]:02X}")

    length = frame[3]
    expected_len = RESP_FIXED_LEN + length * 4
    if len(frame) != expected_len:
        raise FrameError(f"response length {len(frame)} != expected {expected_len}")

    expected_crc = crc16(frame[1:-2])
    received_crc = int.from_bytes(frame[-2:], byteorder="little")
    if expected_crc != received_crc:
        raise FrameError(f"bad CRC: 0x{received_crc:04X} != 0x{expected_crc:04X}")

    seq, resp_raw = frame[1], frame[2]
    try:
        resp: Resp | int = Resp(resp_raw)
    except ValueError:
        resp = resp_raw

    words = _unpack_words(frame[4:-2])
    return Response(seq=seq, resp=resp, words=words)
