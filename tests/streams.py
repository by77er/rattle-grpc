#!/usr/bin/env python3
"""Checks how the greeter ends a long stream of names: when the client goes quiet, and when the server stops.

PYTHONPATH=WHEELS tests/streams.py PID

The greeter has to listen on 127.0.0.1:7010, with its process PID. The last check sends it SIGTERM, after which it has to
exit by itself. Frames are read by hand, since the `h2` library refuses those that come after a GOAWAY, though they may.
"""

import os
import signal
import socket
import sys
import time

import hpack
import hyperframe.frame

PID = int(sys.argv[1])


def message(text):
    """A gRPC message of a `Name`: its string is field 1."""
    data = text.encode()
    body = bytes([10, len(data)]) + data
    return b"\0" + len(body).to_bytes(4, "big") + body


class Call:
    """One GreetAll call on a connection of its own."""

    def __init__(self):
        self.socket = socket.create_connection(("127.0.0.1", 7010), timeout=20)
        self.encoder, self.decoder = hpack.Encoder(), hpack.Decoder()
        self.data, self.fields, self.goaway, self.ended, self.buffer = b"", [], None, False, b""
        fields = [(":method", "POST"), (":scheme", "http"), (":authority", "localhost"),
                  (":path", "/greeter.Greeter/GreetAll"), ("content-type", "application/grpc"), ("te", "trailers"),
                  ("token", "secret")]
        self.socket.sendall(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n" + hyperframe.frame.SettingsFrame(0).serialize()
                            + hyperframe.frame.HeadersFrame(1, self.encoder.encode(fields), flags=["END_HEADERS"]).serialize())

    def send(self, text):
        self.socket.sendall(hyperframe.frame.DataFrame(1, message(text)).serialize())

    def read(self):
        """Takes in the frames that have come, and whether the connection is still there."""
        data = self.socket.recv(65536)
        self.buffer += data
        while len(self.buffer) >= 9:
            frame, length = hyperframe.frame.Frame.parse_frame_header(memoryview(self.buffer[:9]))
            if len(self.buffer) < 9 + length:
                break
            frame.parse_body(memoryview(self.buffer[9:9 + length]))
            self.buffer = self.buffer[9 + length:]
            if isinstance(frame, hyperframe.frame.HeadersFrame):
                self.fields += [(name.decode(), value.decode()) for name, value in self.decoder.decode(frame.data, raw=True)]
            elif isinstance(frame, hyperframe.frame.DataFrame):
                self.data += frame.data
            elif isinstance(frame, hyperframe.frame.GoAwayFrame):
                self.goaway = frame.error_code
            elif isinstance(frame, hyperframe.frame.SettingsFrame) and "ACK" not in frame.flags:
                self.socket.sendall(hyperframe.frame.SettingsFrame(0, flags=["ACK"]).serialize())
            if frame.stream_id == 1 and "END_STREAM" in frame.flags:
                self.ended = True
        return bool(data)

    def greeted(self, name):
        """Sends a name, and waits for its greeting."""
        self.send(name)
        want = f"Hello, {name}!".encode()
        while want not in self.data:
            assert self.read(), "the connection ended"

    def status(self):
        return dict(self.fields).get("grpc-status")


def quiet():
    """A stream of names that goes quiet for longer than two seconds ends with DEADLINE_EXCEEDED."""
    call = Call()
    call.greeted("Ada")
    call.greeted("Bob")
    began = time.time()
    while not call.ended:
        assert call.read(), "the connection ended"
    took = time.time() - began
    assert call.status() == "4", call.fields
    assert 2 <= took < 5, took
    call.socket.close()


def stopped():
    """When the server stops, a stream of names that is under way ends with UNAVAILABLE, and the server exits."""
    call = Call()
    call.greeted("Cy")
    os.kill(PID, signal.SIGTERM)
    began = time.time()
    while call.read():
        pass
    took = time.time() - began
    assert call.ended and call.status() == "14", call.fields
    assert call.goaway == 0, call.goaway
    assert took < 2, took
    for _ in range(50):
        try:
            os.kill(PID, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    raise AssertionError("the greeter didn't exit after it stopped")


failed = []
for check in [quiet, stopped]:
    start = time.time()
    try:
        check()
        print(f"ok {check.__name__} ({time.time() - start:.2f} s)", flush=True)
    except Exception as error:
        failed.append(check.__name__)
        print(f"FAILED {check.__name__}: {type(error).__name__} {str(error)[:300]}", flush=True)
sys.exit(1 if failed else 0)
