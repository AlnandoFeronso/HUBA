import unittest

from tools.hw import contract as con
from tools.hw import frames
from tools.hw.frames import (
    FrameError,
    crc16,
    decode_request,
    decode_response,
    encode_request,
    encode_response,
    response_length,
)


class TestCrcAndGoldenVectors(unittest.TestCase):
    def test_crc_golden(self):
        self.assertEqual(crc16(b"123456789"), 0x29B1)
        self.assertEqual(crc16(b""), 0xFFFF)

    def test_doc3_golden_frames(self):
        # docs/03 section 10 Table 9
        self.assertEqual(
            encode_request(seq=0, cmd=0, addr=con.Reg.ID, length=1),
            bytes.fromhex("A5 00 00 00 01 E1 94"),
        )
        self.assertEqual(
            encode_response(seq=0, resp=con.Resp.OK, words=[0x48554241]),
            bytes.fromhex("5A 00 00 01 41 42 55 48 FC 08"),
        )
        self.assertEqual(
            encode_request(seq=1, cmd=con.CMD_WRITE, addr=con.Reg.SWEEPS, words=[1000]),
            bytes.fromhex("A5 01 01 08 01 E8 03 00 00 E6 31"),
        )
        self.assertEqual(
            encode_response(seq=1, resp=con.Resp.OK, words=[]),
            bytes.fromhex("5A 01 00 00 AC FB"),
        )


class TestRequestCodec(unittest.TestCase):
    def test_write_roundtrip(self):
        words = [0, 1, 0x7FFFFFFF, 0xFFFFFFFF, -1, -123456]
        frame = encode_request(seq=255, cmd=con.CMD_WRITE | con.CMD_INC, addr=0x0F, words=words)
        req = decode_request(frame)
        self.assertEqual(req.seq, 255)
        self.assertEqual(req.cmd, con.CMD_WRITE | con.CMD_INC)
        self.assertTrue(req.write)
        self.assertTrue(req.inc_addr)
        self.assertEqual(req.addr, 0x0F)
        self.assertEqual(req.length, len(words))
        self.assertEqual(req.words, [w & con.M32 for w in words])
        self.assertEqual(req.data, bytes(frame[5:-2]))

    def test_write_length_from_words_and_zero_fill(self):
        req = decode_request(encode_request(1, con.CMD_WRITE, 5, words=[7, 8, 9]))
        self.assertEqual((req.length, req.words), (3, [7, 8, 9]))

        req = decode_request(encode_request(1, con.CMD_WRITE, 5, length=3))
        self.assertEqual((req.length, req.words), (3, [0, 0, 0]))

    def test_read_roundtrip_inc_bit_allowed(self):
        frame = encode_request(seq=42, cmd=con.CMD_INC, addr=con.Reg.BEST_STATE, length=32)
        req = decode_request(frame)
        self.assertFalse(req.write)
        self.assertTrue(req.inc_addr)
        self.assertEqual(req.length, 32)
        self.assertEqual(req.words, [])
        self.assertEqual(len(frame), 7)  # reads carry no data on the wire

    def test_encode_allows_bad_cmd_and_len_zero_for_negative_tests(self):
        f_cmd = encode_request(3, 0x04, 5, length=1)
        self.assertEqual(len(f_cmd), 7)
        with self.assertRaises(FrameError):
            decode_request(f_cmd)

        f_len0 = encode_request(4, con.CMD_WRITE, 5, words=[], length=0)
        self.assertEqual(len(f_len0), 7)
        with self.assertRaises(FrameError):
            decode_request(f_len0)

    def test_argument_validation(self):
        for bad in (-1, 256, True, "1"):
            with self.assertRaises(ValueError):
                encode_request(bad, 0, 0, length=1)
            with self.assertRaises(ValueError):
                encode_request(0, bad, 0, length=1)
            with self.assertRaises(ValueError):
                encode_request(0, 0, bad, length=1)

        with self.assertRaises(ValueError):
            encode_request(0, con.CMD_WRITE, 0, words=[1, 2], length=3)
        with self.assertRaises(ValueError):
            encode_request(0, con.CMD_WRITE, 0)
        with self.assertRaises(ValueError):
            encode_request(0, 0, 0, words=[1], length=1)
        with self.assertRaises(ValueError):
            encode_response(0, con.Resp.OK, list(range(256)))

    def test_decode_rejects_bad_sync_length_crc(self):
        good = encode_request(7, con.CMD_WRITE, 0x05, words=[0xA5A5A5A5])

        with self.assertRaises(FrameError):
            decode_request(b"\x5A" + good[1:])
        with self.assertRaises(FrameError):
            decode_request(good[:-1])
        with self.assertRaises(FrameError):
            decode_request(good + b"\x00")

        corrupt = bytearray(good)
        corrupt[-1] ^= 0x01
        with self.assertRaises(FrameError):
            decode_request(corrupt)


class TestResponseCodec(unittest.TestCase):
    def test_response_roundtrip_and_length(self):
        words = [0x48554241, 0, 0xFFFFFFFF]
        frame = encode_response(19, con.Resp.OK, words)
        self.assertEqual(len(frame), response_length(frame[:4]))
        self.assertEqual(response_length(frame), len(frame))

        resp = decode_response(frame)
        self.assertEqual(resp.seq, 19)
        self.assertEqual(resp.resp, con.Resp.OK)
        self.assertEqual(resp.words, words)
        self.assertEqual(resp.length, 3)
        self.assertEqual(resp.data, bytes(frame[4:-2]))

        empty = encode_response(19, con.Resp.ERR_ADDR)
        self.assertEqual(len(empty), response_length(empty[:4]))
        r_empty = decode_response(empty)
        self.assertEqual(r_empty.resp, con.Resp.ERR_ADDR)
        self.assertEqual(r_empty.words, [])

    def test_response_decode_errors(self):
        good = encode_response(1, con.Resp.OK, [1, 2])
        with self.assertRaises(FrameError):
            decode_response(b"\xA5" + good[1:])
        with self.assertRaises(FrameError):
            decode_response(good[:-2])
        with self.assertRaises(FrameError):
            decode_response(good + b"\x00")
        with self.assertRaises(FrameError):
            response_length(b"\x5A\x00")
        with self.assertRaises(FrameError):
            response_length(b"\xA5\x00\x00\x01")

        bad = bytearray(good)
        bad[4] ^= 1
        with self.assertRaises(FrameError):
            decode_response(bad)


class TestUartLinkDataclassesCompat(unittest.TestCase):
    def test_uartlink_response_build_frame(self):
        r = con.UARTLinkResponse(SEQ=1, RESP=con.Resp.OK, LEN=0)
        self.assertEqual(r.build_frame(), bytes.fromhex("5A 01 00 00 AC FB"))

        payload = (0x48554241).to_bytes(4, "little")
        r2 = con.UARTLinkResponse(SEQ=0, RESP=con.Resp.OK, LEN=1, DATA=payload)
        self.assertEqual(r2.build_frame(), bytes.fromhex("5A 00 00 01 41 42 55 48 FC 08"))
        self.assertEqual(r2.words, [0x48554241])

    def test_uartlink_request_build_frame(self):
        q = con.UARTLinkRequest(
            SEQ=1,
            CMD=con.CMD_WRITE,
            ADDR=con.Reg.SWEEPS,
            LEN=1,
            WRITE=True,
            INC_ADDR=False,
            DATA=(1000).to_bytes(4, "little"),
        )
        self.assertEqual(q.build_frame(), bytes.fromhex("A5 01 01 08 01 E8 03 00 00 E6 31"))
        self.assertEqual(q.words, [1000])


if __name__ == "__main__":
    unittest.main()
