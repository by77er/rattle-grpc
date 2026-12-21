#!/usr/bin/env python3
"""Tries the client against servers that answer in ways that are right and wrong.

    PYTHONPATH=WHEELS fuzz_client.py PROGRAM SECONDS [SEED]        needs the packages h2, hpack and hyperframe

PROGRAM is tests/interop/client. For each run it makes many calls at once on one connection, and prints for each how it
ended: its status, the status's message, and the sizes of the replies before it. Each has to be what this server's answer
means. At the end of a run the server may break off, or send junk. Then each call that is left has to end by itself, with
one status that isn't good.
"""

import collections
import random
import resource
import socket
import struct
import subprocess
import sys
import threading
import time

import h2.config
import h2.connection
import h2.events
import h2.exceptions

PROGRAM, SECONDS = sys.argv[1], float(sys.argv[2])
SEED = int(sys.argv[3]) if len(sys.argv) > 3 else random.randrange(2**32)
CALLS = 200
counts = collections.Counter()

HTTP = {"400": 13, "401": 16, "403": 7, "404": 12, "429": 14, "502": 14, "503": 14, "504": 14, "500": 2, "418": 2}
RESETS = {0: 13, 1: 13, 2: 13, 3: 13, 7: 14, 8: 1, 11: 8, 12: 7}
KINDS = ["fine"] * 6 + ["status"] * 3 + ["only", "none", "bare", "cut", "cut status", "flag", "long", "http", "reset", "words", "junk"]


def varint(value):
    out = bytearray()
    while value > 127:
        out.append(value % 128 + 128)
        value //= 128
    return bytes(out) + bytes([value])


def reply(size):
    """A StreamingOutputCallResponse with a payload of this size."""
    body = b"\x12" + varint(size) + bytes(size)
    return b"\x0a" + varint(len(body)) + body


def framed(body, flag=0):
    return struct.pack(">BI", flag, len(body)) + body


def escaped(text):
    return "".join(chr(byte) if 32 <= byte <= 126 and byte != 37 else f"%{byte:02X}" for byte in text)


class Answer:
    """What the server does with one call, and what the client has to print for it."""

    def __init__(self, rng, name, has_time):
        self.kind = "late" if has_time else rng.choice(KINDS)
        self.head = [(":status", "200"), ("content-type", rng.choice(["application/grpc", "application/grpc+proto"]))]
        sizes = [rng.choice([0, 1, 300, 5000, 70000]) + rng.randrange(50) for _ in range(rng.randrange(5))]
        self.body = b"".join(framed(reply(size)) for size in sizes)
        self.trailers, self.reset, self.ends = [("grpc-status", "0")], None, True
        code, text = 0, b""
        number = rng.randrange(1, 17)
        said = rng.choice([b"", b"no", "nö 😈%\n".encode(), rng.randbytes(20)])
        if self.kind == "status" or self.kind == "cut status":
            code, text, self.trailers = number, said, [("grpc-status", str(number)), ("grpc-message", escaped(said))]
        elif self.kind == "only":
            code, text, sizes, self.body = number, said, [], b""
            self.head += [("grpc-status", str(number)), ("grpc-message", escaped(said))]
            self.trailers = None
        elif self.kind == "none":
            code, text, self.trailers = 2, None, None
            self.body += b"" if self.body else framed(reply(0))
            sizes = sizes or [0]
        elif self.kind == "bare":
            code, text, self.trailers = 2, None, [("x-some", "thing")]
        elif self.kind == "flag":
            code, text, self.body = 13, None, self.body + framed(b"abc", rng.randrange(1, 256))
        elif self.kind == "long":
            code, text = 8, None
            self.body += struct.pack(">BI", 0, rng.randrange(4 * 2**20 + 1, 2**32)) + b"abc"
        elif self.kind == "http":
            status = rng.choice(list(HTTP))
            code, text, sizes, self.trailers = HTTP[status], None, [], None
            self.head = [(":status", status), ("content-type", "text/html")]
            self.body = b"<p>Something else"
        elif self.kind == "reset":
            self.reset = rng.choice(list(RESETS))
            code, text = RESETS[self.reset], None
        elif self.kind == "words":
            word = rng.choice(["", "17", "-1", "abc", "00", "99999999999999999999"])
            # "00" is the number 0 too, as other implementations read it.
            code, text, self.trailers = (0 if word == "00" else 2), b"", [("grpc-status", word)]
        elif self.kind == "junk":
            code, text, self.body = 13, None, self.body + framed(b"\x0a\xff\xff\xff\xff\x7f")
        elif self.kind == "late":
            code, text, self.ends = 4, None, False
        if self.kind in ("cut", "cut status"):
            whole = framed(reply(50))
            self.body += whole[:rng.randrange(1, len(whole))]
            if self.kind == "cut":
                code, text = 13, None
        self.sent, self.began = 0, False
        self.line = (name, code, text, sizes)

    def is_met(self, line):
        name, code, text, sizes = self.line
        got_name, got_code, got_text, *got_sizes = line.split(" ")
        got_text = bytes.fromhex(got_text[1:])
        wanted = [str(size) for size in sizes]
        # A late call is told the replies that came in time, the first of those that the server sent.
        told = got_sizes == wanted[:len(got_sizes)] if self.kind == "late" else got_sizes == wanted
        # HTTP takes spaces off both ends of a field value, and the status message is sent with its spaces as they are.
        return got_code == str(code) and (text is None or text.strip(b" ") == got_text) and told


def serve(rng, connection, answers, until):
    server = h2.connection.H2Connection(h2.config.H2Configuration(client_side=False, header_encoding="utf-8"))
    server.initiate_connection()
    connection.settimeout(0.002)
    going, gone, last_byte = {}, set(), rng.choice([None, None, "break", "junk"])
    begun = 0
    while time.time() < until:
        connection.settimeout(5)
        connection.sendall(server.data_to_send())
        connection.settimeout(0.002)
        try:
            data = connection.recv(65536)
            if not data:
                return None
        except TimeoutError:
            data = b""
        for event in server.receive_data(data):
            if isinstance(event, h2.events.RequestReceived):
                fields = dict(event.headers)
                assert fields["te"] == "trailers" and fields["content-type"] == "application/grpc", fields
                name = fields["x-id"]
                answers[name] = going[event.stream_id] = Answer(rng, name, fields["grpc-timeout"][-1] in "mun")
                begun += 1
            elif isinstance(event, h2.events.DataReceived):
                # What comes after an answer still counts for the connection, so it is given back there.
                if event.flow_controlled_length and event.stream_id in going:
                    server.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
                elif event.flow_controlled_length:
                    server.increment_flow_control_window(event.flow_controlled_length)
            elif isinstance(event, h2.events.StreamReset):
                going.pop(event.stream_id, None)
            elif isinstance(event, h2.events.ConnectionTerminated):
                return None
        for stream in rng.sample(list(going), min(len(going), 8)):
            if advance(rng, server, stream, going[stream]):
                del going[stream]
        if last_byte and begun >= CALLS * 3 // 4:
            connection.settimeout(5)
            connection.sendall(server.data_to_send() + (rng.randbytes(500) if last_byte == "junk" else b""))
            return {answer.line[0] for answer in going.values()}
    raise TimeoutError("the client doesn't end")


def advance(rng, server, stream, answer):
    """Sends some of an answer. It is true once nothing more is to come."""
    only_head = answer.trailers is None and not answer.body
    if not answer.began:
        server.send_headers(stream, answer.head, end_stream=only_head)
        answer.began = True
        return only_head
    left = answer.body[answer.sent:]
    if left:
        part = left[:min(server.local_flow_control_window(stream), 16384, rng.choice([1, 5, 1000, 16384, 16384]))]
        answer.sent += len(part)
        is_last = answer.trailers is None and answer.sent == len(answer.body)
        if part:
            server.send_data(stream, part, end_stream=is_last)
        return is_last
    if answer.reset is not None:
        server.reset_stream(stream, answer.reset)
    elif answer.ends:
        server.send_headers(stream, answer.trailers, end_stream=True)
    return answer.reset is not None or answer.ends


def limit():
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))


def one_run(rng):
    listener = socket.create_server(("127.0.0.1", 0))
    program = subprocess.Popen([PROGRAM, str(listener.getsockname()[1]), "fuzz", str(CALLS)], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, preexec_fn=limit)
    killer = threading.Timer(40, program.kill)
    killer.start()
    connection, _ = listener.accept()
    answers = {}
    left = serve(rng, connection, answers, time.time() + 30)
    # Junk in the socket would make the close a reset, which is a way to break off too.
    connection.close()
    output = program.stdout.read()
    killer.cancel()
    assert program.wait() == 0, f"the program ended with {program.returncode}: {output[-600:]}"
    lines = {line.split(" ")[0]: line for line in output.splitlines()}
    assert len(output.splitlines()) == len(lines) == CALLS, f"{len(output.splitlines())} statuses for {CALLS} calls"
    for name, line in lines.items():
        answer = answers.get(name)
        if answer and answer.is_met(line):
            counts[answer.kind] += 1
        else:
            # Its answer was on the way when the connection broke off, or it had none.
            code = line.split(" ")[1]
            assert left is not None and code not in ("0",), f"{answer and (answer.kind, answer.line)} gave {line[:300]}"
            assert code == "14" or answer and answer.line[1] == int(code), f"a call that broke off gave {line[:300]}"
            counts["broken off"] += 1


def main():
    end, runs = time.time() + SECONDS, 0
    while time.time() < end:
        seed = f"{SEED}/{runs}"
        try:
            one_run(random.Random(seed))
        except Exception as error:
            print(f"FAILED seed {seed}: {type(error).__name__} {error}")
            sys.exit(1)
        runs += 1
    print(f"ok {runs} connections, seed {SEED}: {dict(counts)}")


main()
