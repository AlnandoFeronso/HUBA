import os
import select
import threading
import unittest

from tools.hw import contract as con
from tools.hw import frames
from tools.hw.emulator import Emulator


class Link:
    """Small UART master helper driving Emulator.feed / read_tx."""

    def __init__(self, dev: Emulator):
        self.dev = dev
        self.seq = 0

    def next_seq(self) -> int:
        s = self.seq
        self.seq = (self.seq + 1) & 0xFF
        return s

    def request(self, seq: int, cmd: int, addr, words=None, length=None, now: float = 0.0):
        f = frames.encode_request(int(seq), int(cmd), int(addr), words=words, length=length)
        self.dev.feed(f, now=now)
        raw = self.dev.read_tx(65536)
        return frames.decode_response(raw), raw

    def write(self, addr, words, inc: bool = False, seq=None):
        if isinstance(words, int):
            words = [words]
        if seq is None:
            seq = self.next_seq()
        cmd = con.CMD_WRITE | (con.CMD_INC if inc else 0)
        resp, raw = self.request(seq, cmd, addr, words=words)
        if resp.resp != con.Resp.OK:
            raise AssertionError(f"write to 0x{int(addr):02X} failed: {resp}")
        return resp, raw

    def read(self, addr, length: int = 1, inc: bool = False, seq=None):
        if seq is None:
            seq = self.next_seq()
        cmd = con.CMD_INC if inc else 0
        resp, raw = self.request(seq, cmd, addr, length=length)
        if resp.resp != con.Resp.OK:
            raise AssertionError(f"read from 0x{int(addr):02X} failed: {resp}")
        return resp.words, raw


class TestUartStreamingAndErrors(unittest.TestCase):
    def test_golden_id_read_byte_by_byte(self):
        dev = Emulator()
        frame = bytes.fromhex("A5 00 00 00 01 E1 94")
        golden_resp = bytes.fromhex("5A 00 00 01 41 42 55 48 FC 08")

        for i, b in enumerate(frame):
            self.assertEqual(dev.read_tx(64), b"")
            dev.feed(bytes([b]), now=i * 0.0005)  # 0.5 ms gaps, below 20 ms

        self.assertEqual(dev.read_tx(64), golden_resp)
        self.assertEqual(dev.read_tx(64), b"")

    def test_garbage_before_sync_and_multiple_frames_in_one_feed(self):
        dev = Emulator()
        link = Link(dev)

        f1 = frames.encode_request(10, 0, con.Reg.ID, length=1)
        f2 = frames.encode_request(11, con.CMD_WRITE, con.Reg.SCRATCH, words=[0xDEADBEEF])
        f3 = frames.encode_request(12, 0, con.Reg.SCRATCH, length=1)

        stream = b"\x00\xff\x5a\x12\x99" + f1 + b"\x13" + f2 + f3 + b"\x00\x5a"
        dev.feed(stream)

        got = dev.read_tx(4096)
        self.assertEqual(len(got), 26)
        r1 = frames.decode_response(got[:10])
        self.assertEqual((r1.seq, r1.resp, r1.words), (10, con.Resp.OK, [con.ID]))
        r2 = frames.decode_response(got[10:16])
        self.assertEqual((r2.seq, r2.resp, r2.words), (11, con.Resp.OK, []))
        r3 = frames.decode_response(got[16:26])
        self.assertEqual((r3.seq, r3.resp, r3.words), (12, con.Resp.OK, [0xDEADBEEF]))

        # Trailing bytes without a sync or incomplete frame produce nothing.
        self.assertEqual(dev.read_tx(16), b"")
        link.write(con.Reg.SCRATCH, 0x55)  # link still aligned

    def test_partial_read_tx(self):
        dev = Emulator()
        link = Link(dev)
        link.write(con.Reg.SCRATCH, 0x1234)

        expected = frames.encode_response(77, con.Resp.OK, [0] * 32)
        dev.feed(frames.encode_request(77, con.CMD_INC, con.Reg.BEST_STATE, length=32))
        self.assertEqual(dev.read_tx(0), b"")

        part1 = dev.read_tx(10)
        self.assertEqual(part1, expected[:10])
        part2 = dev.read_tx(500)
        self.assertEqual(part1 + part2, expected)
        self.assertEqual(dev.read_tx(10), b"")

    def test_frame_timeout_20ms_rule(self):
        dev = Emulator()
        link = Link(dev)

        # Gap exactly 20 ms is NOT over 20 ms -> frame survives.
        f_ok = frames.encode_request(1, con.CMD_WRITE, con.Reg.SCRATCH, words=[111])
        half = len(f_ok) // 2
        dev.feed(f_ok[:half], now=5.0)
        self.assertEqual(dev.read_tx(16), b"")
        dev.feed(f_ok[half:], now=5.0 + con.FRAME_TIMEOUT_S)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 111)
        self.assertEqual(frames.decode_response(dev.read_tx(16)).resp, con.Resp.OK)

        # Gap > 20 ms drops the partial frame with no response.
        f_drop = frames.encode_request(2, con.CMD_WRITE, con.Reg.SCRATCH, words=[222])
        dev.feed(f_drop[:half], now=10.0)
        dev.feed(f_drop[half:], now=10.0 + con.FRAME_TIMEOUT_S + 0.0005)
        self.assertEqual(dev.read_tx(64), b"")
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 111)  # dropped, nothing executed

        # Empty feed advancing time past the timeout also drops the partial frame.
        dev.feed(f_drop[:3], now=20.0)
        dev.feed(b"", now=20.03)
        self.assertEqual(dev.read_tx(64), b"")

        # Subsequent frame parses cleanly after drops.
        link.write(con.Reg.SCRATCH, 333)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 333)

    def test_float_timestamp_exact_boundary_not_dropped_by_rounding(self):
        dev = Emulator()
        f = frames.encode_request(1, con.CMD_WRITE, con.Reg.SCRATCH, words=[42])
        dev.feed(f[:4], now=0.01)
        dev.feed(f[4:], now=0.03)  # 0.03 - 0.01 has tiny IEEE754 excess over 0.02
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 42)

    def test_bad_crc_returns_err_crc_and_executes_nothing(self):
        dev = Emulator()
        link = Link(dev)
        link.write(con.Reg.SCRATCH, 0x1111)

        # Payload includes bytes equal to SYNC_REQ to test frame-boundary consumption.
        bad = bytearray(
            frames.encode_request(23, con.CMD_WRITE, con.Reg.SCRATCH, words=[0xA50000A5])
        )
        bad[-1] ^= 0xFF

        next_f = frames.encode_request(24, 0, con.Reg.SCRATCH, length=1)
        dev.feed(bytes(bad) + next_f)

        raw_err = dev.read_tx(6)
        r_err = frames.decode_response(raw_err)
        self.assertEqual((r_err.seq, r_err.resp, r_err.words), (23, con.Resp.ERR_CRC, []))
        self.assertEqual(raw_err[:4], bytes([con.SYNC_RESP, 23, con.Resp.ERR_CRC, 0]))

        r_next = frames.decode_response(dev.read_tx(64))
        self.assertEqual((r_next.seq, r_next.words), (24, [0x1111]))  # unchanged

    def test_bad_cmd_and_len_zero_get_err_cmd_without_desync(self):
        dev = Emulator()
        link = Link(dev)
        link.write(con.Reg.SCRATCH, 0x7777)

        frames_to_send = [
            frames.encode_request(1, 0x04, con.Reg.SCRATCH, length=1),
            frames.encode_request(2, 0x80, con.Reg.SCRATCH, length=3),
            frames.encode_request(3, 0xFF, con.Reg.SCRATCH, words=[9, 9]),
            frames.encode_request(4, con.CMD_WRITE, con.Reg.SCRATCH, words=[], length=0),
            frames.encode_request(5, 0, con.Reg.SCRATCH, length=0),
        ]
        followup = frames.encode_request(6, 0, con.Reg.SCRATCH, length=1)
        dev.feed(b"".join(frames_to_send) + followup)

        for expected_seq in (1, 2, 3, 4, 5):
            raw = dev.read_tx(6)
            self.assertEqual(raw, frames.encode_response(expected_seq, con.Resp.ERR_CMD))
            r = frames.decode_response(raw)
            self.assertEqual((r.seq, r.resp, r.words), (expected_seq, con.Resp.ERR_CMD, []))
            self.assertEqual(len(raw), 6)

        r_last = frames.decode_response(dev.read_tx(64))
        self.assertEqual((r_last.seq, r_last.words), (6, [0x7777]))
        self.assertEqual(dev.read_tx(64), b"")

    def test_bad_register_address_and_read_only_writes(self):
        dev = Emulator()
        link = Link(dev)

        for bad_addr in (0x19, 0x7F, 0xA0, 0xFF):
            resp, _ = link.request(link.next_seq(), 0, bad_addr, length=1)
            self.assertEqual((resp.resp, resp.words), (con.Resp.ERR_ADDR, []))
            resp, _ = link.request(link.next_seq(), con.CMD_WRITE, bad_addr, words=[1])
            self.assertEqual((resp.resp, resp.words), (con.Resp.ERR_ADDR, []))

        ro_addrs = sorted(set(int(r) for r in con.READ_ONLY) | {0x80, 0x90, 0x9F})
        self.assertTrue(con.is_read_only(con.Reg.ID))
        for addr in ro_addrs:
            resp, _ = link.request(
                link.next_seq(), con.CMD_WRITE, addr, words=[0x12345678]
            )
            self.assertEqual(resp.resp, con.Resp.ERR_ADDR, f"addr 0x{addr:02X}")

        self.assertEqual(link.read(con.Reg.ID)[0], [con.ID])
        self.assertEqual(link.read(con.Reg.BEST_E)[0], [con.BEST_E_RESET])
        self.assertEqual(link.read(con.Reg.BEST_SWEEP)[0], [con.BEST_SWEEP_NONE])

        # CTRL reads as 0 and a zero write is a harmless OK.
        self.assertEqual(link.read(con.Reg.CTRL)[0], [0])
        link.write(con.Reg.CTRL, 0)

    def test_multiword_error_is_atomic_and_inc_wraps(self):
        dev = Emulator()
        link = Link(dev)
        dev.reg_write(con.Reg.FLIP_COUNT, 7)

        # Word 0 -> FLIP_COUNT (0x15, writable), word 1 -> CYCLES_LO (0x16, read-only).
        resp, _ = link.request(
            link.next_seq(),
            con.CMD_WRITE | con.CMD_INC,
            con.Reg.FLIP_COUNT,
            words=[99, 123],
        )
        self.assertEqual(resp.resp, con.Resp.ERR_ADDR)
        self.assertEqual(dev.reg_read(con.Reg.FLIP_COUNT), 7)  # word 0 not written

        # Non-incrementing multi-word write hits SCRATCH three times.
        link.write(con.Reg.SCRATCH, [10, 20, 30], inc=False)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 30)

        # Read starting at W_DATA (0x0F) with LEN=250 and INC wraps through invalid
        # addresses (e.g. 0x19): rejected up front, W_ADDR side effect never happens.
        w_addr_before = dev.reg_read(con.Reg.W_ADDR)
        resp, _ = link.request(
            link.next_seq(), con.CMD_INC, con.Reg.W_DATA, length=250
        )
        self.assertEqual(resp.resp, con.Resp.ERR_ADDR)
        self.assertEqual(dev.reg_read(con.Reg.W_ADDR), w_addr_before)
        self.assertEqual(dev.reg_read(con.Reg.STATUS) & int(con.Status.ERR), 0)


class TestUartRetriesAndBusy(unittest.TestCase):
    def test_write_dedup_by_seq_and_reads_execute_again(self):
        dev = Emulator()
        link = Link(dev)

        f = frames.encode_request(50, con.CMD_WRITE, con.Reg.SCRATCH, words=[0xAAAA])
        dev.feed(f)
        raw_first = dev.read_tx(64)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 0xAAAA)

        # Exact retransmission: old response repeated, not executed again.
        dev.feed(f)
        self.assertEqual(dev.read_tx(64), raw_first)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 0xAAAA)

        # Same SEQ with different payload is still not executed ("same SEQ as previous write").
        dev.feed(frames.encode_request(50, con.CMD_WRITE, con.Reg.SCRATCH, words=[0xBBBB]))
        self.assertEqual(dev.read_tx(64), raw_first)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 0xAAAA)

        # Dedup on side-effecting registers: W_ADDR advances only once.
        base = con.mem_addr(con.Region.LUT, 0, 10)
        link.write(con.Reg.W_ADDR, base)
        link.write(con.Reg.W_DATA, [0x1234, 0x5678], seq=60)
        self.assertEqual(dev.reg_read(con.Reg.W_ADDR), base + 2)
        link.write(con.Reg.W_DATA, [0x1234, 0x5678], seq=60)  # repeat -> deduped
        self.assertEqual(dev.reg_read(con.Reg.W_ADDR), base + 2)

        link.write(con.Reg.W_ADDR, base)
        self.assertEqual(link.read(con.Reg.W_DATA, length=3, inc=False)[0], [0x1234, 0x5678, 0])

        # Interleaved read does not clear the previous-write SEQ record.
        link.write(con.Reg.SCRATCH, 0x100, seq=70)
        link.read(con.Reg.SCRATCH, seq=71)
        link.write(con.Reg.SCRATCH, 0x200, seq=70)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 0x100)

        # Reads with the same SEQ execute again (SEED auto-increments SEED_IDX).
        link.write(con.Reg.SEED_IDX, 0)
        v1 = link.read(con.Reg.SEED, seq=80)[0]
        v2 = link.read(con.Reg.SEED, seq=80)[0]
        self.assertEqual(v1, [con.reset_seed(0)])
        self.assertEqual(v2, [con.reset_seed(1)])
        self.assertEqual(dev.reg_read(con.Reg.SEED_IDX), 2)

    def test_busy_allows_reads_and_only_single_word_ctrl_write(self):
        dev = Emulator()
        link = Link(dev)
        dev.reg_write(con.Reg.SCRATCH, 0x42)
        dev._busy = True

        self.assertEqual(link.read(con.Reg.ID)[0], [con.ID])
        self.assertEqual(link.read(con.Reg.STATUS)[0][0] & int(con.Status.BUSY), 1)

        resp, _ = link.request(
            link.next_seq(), con.CMD_WRITE, con.Reg.SCRATCH, words=[0x99]
        )
        self.assertEqual(resp.resp, con.Resp.ERR_BUSY)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 0x42)

        # Multi-word write even to CTRL is not allowed while busy.
        resp, _ = link.request(
            link.next_seq(), con.CMD_WRITE, con.Reg.CTRL, words=[0, 0]
        )
        self.assertEqual(resp.resp, con.Resp.ERR_BUSY)

        # One-word CTRL write is allowed; non-STOP/SOFT_RESET bits are ignored while busy.
        dev._err = True
        dev._err_code = con.ErrCode.BAD_CONFIG
        link.write(con.Reg.CTRL, int(con.Ctrl.CLEAR_ERR) | int(con.Ctrl.CLEAR_BEST))
        self.assertTrue(dev._err)  # CLEAR_ERR ignored during a run
        self.assertTrue(dev._busy)

        link.write(con.Reg.CTRL, int(con.Ctrl.STOP))
        self.assertTrue(dev._stop_requested)

        # SOFT_RESET acts during a run and clears BUSY.
        link.write(con.Reg.CTRL, int(con.Ctrl.SOFT_RESET))
        self.assertFalse(dev._busy)
        self.assertFalse(dev._err)
        self.assertEqual(dev.reg_read(con.Reg.SCRATCH), 0)


@unittest.skipIf(os.name != "posix", "pseudo-terminals need POSIX (Linux / WSL / macOS)")
class TestPtyTransport(unittest.TestCase):
    def test_golden_id_over_pty(self):
        dev = Emulator()
        self.assertTrue(dev.create_device())
        self.assertIsNotNone(dev.port)

        client_fd = os.open(dev.port, os.O_RDWR | os.O_NOCTTY)
        t = threading.Thread(target=dev.emulate_device, daemon=True)
        t.start()
        try:
            os.write(client_fd, bytes.fromhex("A5 00 00 00 01 E1 94"))
            got = bytearray()
            deadline_iters = 200
            for _ in range(deadline_iters):
                ready, _, _ = select.select([client_fd], [], [], 0.01)
                if ready:
                    got.extend(os.read(client_fd, 64))
                if len(got) >= 10:
                    break
            self.assertEqual(bytes(got[:10]), bytes.fromhex("5A 00 00 01 41 42 55 48 FC 08"))
        finally:
            dev.stop_emulation()
            t.join(timeout=2.0)
            os.close(client_fd)
            dev.close_device()

        self.assertFalse(t.is_alive())
        self.assertIsNone(dev.master_fd)
        self.assertIsNone(dev.port)


if __name__ == "__main__":
    unittest.main()
