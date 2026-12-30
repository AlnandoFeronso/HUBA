import classes as cl
import binascii
import os
import pty
import tty
import select

class Emulator:
    def __init__(self, baudrate= 115200, timeout=1):
        self.baudrate = baudrate
        self.timeout = timeout

        self.master_fd = None
        self.slave_fd = None
        self.port = None

    # Transport

    def create_device(self):
        try:
            # Creating pseudo terminal
            self.master_fd, self.slave_fd = pty.openpty()
            tty.setraw(self.slave_fd)
            self.port = os.ttyname(self.slave_fd)

            print("HUBA emulator created")
            print(f"Port: {self.port}")

            return True

        except Exception as e:
            print(f"Error: {e}")
            self.close_device()
            return False

    def emulate_device(self):
        print("Emulator started")

        buffer = bytearray()

        try:
            while True:
                ready, _, _ = select.select([self.master_fd], [], [], 0.1)

                if not ready:
                    continue

                data = os.read(self.master_fd, 1024)

                if not data:
                    continue

                print(f"Got {data.hex(' ')}")

                buffer.extend(data)

                frames = self.extract_frames(buffer)

                for frame in frames:
                    request = self.parse_request(frame)

                    if request is not None:
                        self.handle_request(request)

        except KeyboardInterrupt:
            print("Stopping")

    def close_device(self):
        for fd in (self.master_fd, self.slave_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

        self.master_fd = None
        self.slave_fd = None

    # Protocol

    def extract_frames(self, buffer):
        frames = []

        while True:
            # Find sync byte
            try:
                sync = buffer.index(0xA5)
            except ValueError:
                buffer.clear()
                break

            # Removing garbage before sync
            if sync:
                del buffer[:sync]

            # Minimum request size: 7 bytes
            if len(buffer) < 7:
                break

            cmd = buffer[2]
            length = buffer[4]

            # Determine complete frame length
            if cmd & 0xFC or length == 0:
                del buffer[0]
                continue

            data_length = length * 4 if cmd & 0x01 else 0
            frame_length = 7 + data_length

            if len(buffer) < frame_length:
                break

            frame = bytes(buffer[:frame_length])

            # CRC
            expected_crc = binascii.crc_hqx(frame[1:-2], 0xFFFF)
            received_crc = int.from_bytes(frame[-2:], "little")

            if expected_crc != received_crc:
                # Trying to find another sync byte
                del buffer[0]
                continue

            frames.append(frame)
            del buffer[:frame_length]

        return frames

    def parse_request(self, frame):
        seq = frame[1]
        cmd = frame[2]
        addr = frame[3]
        length = frame[4]

        is_write = bool(cmd & 0x01)
        increment = bool(cmd & 0x02)

        if is_write:
            data = frame[5:-2]
        else:
            data = None

        request = cl.UARTLinkRequest(SEQ=seq, CMD=cmd, ADDR=addr, LEN=length, WRITE=is_write, INC_ADDR=increment, DATA=data)

        print({
            "seq": seq,
            "cmd": cmd,
            "addr": addr,
            "length": length,
            "write": is_write,
            "increment": increment,
            "data": data,
        })

        return request

    def send_response(self, response: cl.UARTLinkResponse):
        frame = response.build_frame()
        os.write(self.master_fd, frame)

    # Devivce

    def handle_request(self, request: cl.UARTLinkRequest):
        # todo handle_request
        if request.WRITE:
            self.write_register(request.ADDR, request.DATA)
            data = None
        else:
            data = self.read_register(request.ADDR)

        print("handle_request")

        # sending response to request
        sequence = request.SEQ
        length = request.LEN

        response = cl.UARTLinkResponse(SEQ=sequence, RESP=cl.Response.Ok, LEN=length, DATA=data)
        self.send_response(response)

    def read_register(self, addr):
        print("read_register")
        return bytes.fromhex("01 02")

    def write_register(self, addr, value):
        print("write_register")

if __name__ == "__main__":
    emulator = Emulator()

    if emulator.create_device():
        try:
            emulator.emulate_device()
        finally:
            emulator.close_device()

# tested on:
# python3 -m serial.tools.miniterm /dev/pts/2 115200
# python3 -c "import serial, time; s=serial.Serial('/dev/pts/3', 115200, timeout=1); s.write(bytes.fromhex('A5 01 01 08 01 E8 03 00 00 E6 31')); time.sleep(0.2); print(s.read_all().hex(' '))"