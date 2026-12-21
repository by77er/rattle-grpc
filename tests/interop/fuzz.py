#!/usr/bin/env python3
"""Calls the interoperability server in ways that are right and wrong, many at once, with bodies split anywhere.

    fuzz.py PORT SECONDS PID [SEED]        needs the packages h2, hpack and hyperframe

Each call has a status that it must get, and replies whose sizes only that call asked for. It also checks that a response
has its head first, then whole messages, and then one status with nothing after it.
"""

import contextlib
import os
import random
import select
import socket
import struct
import sys
import threading
import time

import h2.config
import h2.connection
import h2.errors
import h2.events
import h2.exceptions

MOST_MEMORY = 400  # MiB
counts, wrong, lock = {}, [], threading.Lock()


def varint(value):
    out = bytearray()
    while value > 127:
        out.append(value % 128 + 128)
        value //= 128
    return bytes(out) + bytes([value])


def message(rng, sizes, wait=0):
    """A StreamingOutputCallRequest that asks for replies of these sizes, with a payload and an unknown field."""
    out = b""
    for size in sizes:
        one = b"\x08" + varint(size) + (b"\x10" + varint(wait) if wait else b"")
        out += b"\x12" + varint(len(one)) + one
    if rng.random() < 0.5:
        body = rng.randbytes(rng.choice([0, 3, 200, 20000]))
        body = b"\x12" + varint(len(body)) + body
        out += b"\x1a" + varint(len(body)) + body
    if rng.random() < 0.3:
        out += b"\xfa\x3e" + varint(4) + rng.randbytes(4)
    return out


def frame(body, flag=0):
    return struct.pack(">BI", flag, len(body)) + body


class Call:
    def __init__(self, rng):
        self.kind = rng.choice(["fine"] * 8 + ["cut", "flag", "long", "junk", "timeout", "type", "path", "encoding", "late",
                                             "none", "many", "gone"])
        self.sizes, self.status, self.http = [], "0", "200"
        path, extra, body = "FullDuplexCall", [], b""
        for _ in range(rng.randrange(4)):
            sizes = [rng.choice([1, 7, 300, 5000, 40000]) + rng.randrange(50) for _ in range(rng.randrange(4))]
            self.sizes += sizes
            body += frame(message(rng, sizes))
        self.id = b"%016x" % rng.getrandbits(64)
        self.must_reply_all = True
        if self.kind == "cut":
            whole = frame(message(rng, [5]) + b"x")
            body, self.status = body + whole[:rng.randrange(1, len(whole))], "13"
        elif self.kind == "flag":
            body, self.status = body + frame(b"", rng.randrange(1, 256)), "13"
        elif self.kind == "long":
            body, self.status = body + struct.pack(">BI", 0, rng.randrange(4 * 2**20 + 1, 2**32)) + b"abc", "8"
        elif self.kind == "junk":
            body, self.status = body + frame(b"\x12\xff\xff\xff\xff\x7f"), "13"
        elif self.kind == "timeout":
            extra, self.status, self.sizes = [("grpc-timeout", rng.choice(["", "5", "S", "123456789S", "-1S", "1x"]))], "13", []
        elif self.kind == "type":
            self.http, self.sizes = "415", []
        elif self.kind == "path":
            path, self.status, self.sizes = rng.choice(["Nothing", "fullduplexcall", "FullDuplexCall/"]), "12", []
        elif self.kind == "encoding":
            extra, self.status, self.sizes = [("grpc-encoding", "gzip")], "12", []
        elif self.kind == "late":
            body, self.sizes = frame(message(rng, [9, 9], 60_000_000)), []
            extra, self.status = [("grpc-timeout", f"{rng.randrange(1, 80)}m")], "4"
        elif self.kind == "none":
            path, body, self.sizes, self.status = "EmptyCall", b"", [], "12"
        elif self.kind == "many":
            path, body, self.sizes, self.status = "EmptyCall", frame(b"") + frame(b""), [], "12"
        kind = "text/plain" if self.kind == "type" else rng.choice(["application/grpc", "application/grpc+proto"])
        self.head = [(":method", "POST"), (":scheme", "http"), (":authority", "a"), (":path", "/grpc.testing.TestService/" + path),
                     ("content-type", kind), ("te", "trailers"), ("x-grpc-test-echo-initial", self.id)] + extra
        self.left = body
        self.reset_at = rng.randrange(len(body) + 1) if self.kind == "gone" else None
        self.sent, self.closed_here = 0, False
        self.heads, self.data, self.ended = [], b"", False

    def check(self):
        """What is wrong with the answer, or none."""
        fields = [dict(head) for head in self.heads]
        if self.kind == "type":
            return None if fields[0][b":status"] == b"415" and len(fields) == 1 else "the wrong answer to a wrong type"
        if fields[0].get(b":status") != b"200":
            return f"HTTP status {fields[0].get(b':status')}"
        statuses = [value for head in self.heads for name, value in head if name == b"grpc-status"]
        if statuses != [self.status.encode()]:
            return f"statuses {statuses} and not {self.status}"
        if b"grpc-status" not in fields[-1] or len(fields) > 2:
            return "the status isn't at the end"
        sizes, data = [], self.data
        while data:
            flag, size = struct.unpack(">BI", data[:5]) if len(data) >= 5 else (9, 0)
            if flag != 0 or len(data) < 5 + size:
                return "a message that isn't whole"
            sizes.append(size)
            data = data[5 + size:]
        want = [reply_size(size) for size in self.sizes]
        if sizes != want[:len(sizes)] or self.status == "0" and sizes != want:
            return f"replies of sizes {sizes} and not {want}"
        if self.sizes and sizes and fields[0].get(b"x-grpc-test-echo-initial") != self.id:
            return "the metadata of another call"
        return None


def reply_size(size):
    inner = 1 + len(varint(size)) + size
    return 1 + len(varint(inner)) + inner


def connection(rng, port, end):
    sock = socket.create_connection(("127.0.0.1", port))
    sock.settimeout(20)
    h2c = h2.connection.H2Connection(h2.config.H2Configuration(header_encoding=None))
    h2c.initiate_connection()
    h2c.update_settings({4: rng.choice([500, 5000, 65535, 2**20])})
    h2c.increment_flow_control_window(2**20)
    calls, total = {}, rng.randrange(1, 60)
    while (total > 0 or calls) and not wrong:
        if time.time() > end:
            total = 0
        while total > 0 and len(calls) < 30 and rng.random() < 0.7:
            total -= 1
            call, stream = Call(rng), h2c.get_next_available_stream_id()
            calls[stream] = call
            h2c.send_headers(stream, call.head)
        more = total > 0 and len(calls) < 30
        for stream, call in list(calls.items()):
            while not call.closed_here and not call.ended:
                room = min(h2c.local_flow_control_window(stream), 16384, max(1, rng.choice([1, 4, 100, 16384])))
                if call.reset_at is not None and call.sent >= call.reset_at:
                    h2c.reset_stream(stream, h2.errors.ErrorCodes.CANCEL)
                    del calls[stream]
                    count(call.kind)
                    break
                part = call.left[:room]
                if call.left and not part:
                    break
                call.left, call.sent = call.left[len(part):], call.sent + len(part)
                call.closed_here = not call.left and call.reset_at is None
                h2c.send_data(stream, part, end_stream=call.closed_here)
                if rng.random() < 0.3:
                    more = more or not call.closed_here
                    break
        sock.sendall(h2c.data_to_send())
        if not calls or more and not select.select([sock], [], [], 0)[0]:
            continue
        for event in h2c.receive_data(sock.recv(65536)):
            call = calls.get(getattr(event, "stream_id", None))
            if isinstance(event, h2.events.ConnectionTerminated):
                raise RuntimeError(f"GOAWAY {event.error_code} {event.additional_data}")
            if isinstance(event, h2.events.DataReceived):
                h2c.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
            if call is None:
                continue
            if isinstance(event, (h2.events.ResponseReceived, h2.events.TrailersReceived)):
                call.heads.append(event.headers)
            elif isinstance(event, h2.events.DataReceived):
                call.data += event.data
            elif isinstance(event, h2.events.StreamReset):
                raise RuntimeError(f"a {call.kind} call was reset with {event.error_code}, after {len(call.heads)} heads")
            elif isinstance(event, h2.events.StreamEnded):
                call.ended = True
                problem = call.check()
                if problem:
                    raise RuntimeError(f"a {call.kind} call: {problem}")
                if not call.closed_here:
                    with contextlib.suppress(h2.exceptions.StreamClosedError):  # the server may have done it
                        h2c.reset_stream(event.stream_id, h2.errors.ErrorCodes.NO_ERROR)
                del calls[event.stream_id]
                count(call.kind)
        sock.sendall(h2c.data_to_send())
    sock.close()


def count(kind):
    with lock:
        counts[kind] = counts.get(kind, 0) + 1


def worker(rng, port, end):
    while time.time() < end and not wrong:
        try:
            connection(rng, port, end)
        except Exception as error:  # anything at all is worth a look
            wrong.append(repr(error))


def memory(pid):
    with open(f"/proc/{pid}/status", encoding="ascii") as status:
        return next(int(line.split()[1]) // 1024 for line in status if line.startswith("VmRSS"))


def main():
    port, seconds, pid = int(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3])
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else random.randrange(2**32)
    end, most = time.time() + seconds, 0
    threads = [threading.Thread(target=worker, args=(random.Random(f"{seed}/{i}"), port, end)) for i in range(6)]
    for thread in threads:
        thread.start()
    while any(thread.is_alive() for thread in threads):
        most = max(most, memory(pid))
        time.sleep(0.2)
    print(f"seed {seed}: {sum(counts.values())} calls {counts}, at most {most} MiB, now {memory(pid)} MiB")
    if most > MOST_MEMORY:
        wrong.append("too much memory")
    for problem in wrong:
        print("wrong:", problem)
    sys.stdout.flush()
    os._exit(1 if wrong else 0)


main()
