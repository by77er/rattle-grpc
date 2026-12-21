"""Compares this library with protoc's own --decode and --encode, on random messages and on broken ones.

For the bytes of each case, both have to read them or both refuse them. Where they read them, protoc has to see the same
message in what this library writes, and this library has to read what protoc writes.

There is one difference that is meant: a tag of five bytes that has more than 32 bits. protoc drops the bits above those,
so it reads a field of another number. This library refuses the message.
"""

import argparse
import concurrent.futures
import os
import random
import re
import subprocess
import sys
import threading

import wire


LONG_TAG = re.compile(rb"[\x80-\xff]{4}[\x10-\x7f]", re.DOTALL)


class Testee:
    """The program under test, as the conformance suite talks to it."""

    def __init__(self, path):
        self.run = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.lock = threading.Lock()

    def round(self, kind, data):
        """What it writes for a message that it reads from `data`, or None if it refuses that."""
        request = wire.sized(1, data) + wire.tag(3, 0) + b"\x01" + wire.sized(4, kind.encode())
        with self.lock:
            self.run.stdin.write(len(request).to_bytes(4, "little") + request)
            self.run.stdin.flush()
            size = self.run.stdout.read(4)
            if len(size) != 4:
                sys.exit(f"the program under test stopped at {kind} {data.hex()}")
            answer = self.run.stdout.read(int.from_bytes(size, "little"))
        ((number, value),) = descriptor.fields(answer)
        if number == 3:
            return value
        if number == 1:
            return None
        sys.exit(f"{value.decode()}: {kind} {data.hex()}")


def main():
    options = argparse.ArgumentParser()
    for name in ("protoc", "testee", "include", "demo", "ring", "suite", "codegen"):
        options.add_argument(f"--{name}", required=True)
    options.add_argument("--cases", type=int, default=3000)
    options.add_argument("--seed", type=int, default=1)
    options = options.parse_args()
    sys.path.insert(0, options.codegen)
    global descriptor
    import descriptor

    include = options.include.removesuffix("/google/protobuf/any.proto")
    suite = options.suite.removesuffix("/google/protobuf/test_messages_proto3.proto")
    kinds = [("demo.v1.Shape", options.demo, []), ("ring.Tree", options.ring, []),
             ("protobuf_test_messages.proto3.TestAllTypesProto3", options.suite, [f"-I{suite}"])]
    chance, testee, samples = random.Random(options.seed), Testee(options.testee), {}

    def protoc(how, kind, file, more, data):
        run = subprocess.run([options.protoc, f"-I{include}", *more, f"-I{os.path.dirname(file)}", f"--{how}={kind}", file],
                             input=data, capture_output=True, check=False)
        return run.stdout if run.returncode == 0 else None

    for kind, file, more in kinds:
        raw = subprocess.run([options.protoc, f"-I{include}", *more, f"-I{os.path.dirname(file)}", "--include_imports",
                              "--descriptor_set_out=/dev/stdout", file], capture_output=True, check=True).stdout
        files = [descriptor.File(value) for _, value in descriptor.fields(raw)]
        samples[kind] = wire.Samples(files, chance)

    def check(case):
        (kind, file, more), data = case
        theirs, ours = protoc("decode", kind, file, more, data), testee.round(kind, data)
        if theirs is None or ours is None:
            if ours is None and theirs is not None and LONG_TAG.search(data):
                return LONG_TAG, False
            return None if theirs is ours else f"only {'this library' if theirs is None else 'protoc'} reads", False
        if protoc("decode", kind, file, more, ours) != theirs:
            return "what this library writes differs from", True
        written = protoc("encode", kind, file, more, theirs)
        if written is not None:
            again = testee.round(kind, written)
            if again is None or protoc("decode", kind, file, more, again) != protoc("decode", kind, file, more, written):
                return "this library misreads what protoc writes of", True
        return None, True

    def cases():
        for count in range(options.cases):
            kind = kinds[count % 3]
            data = samples[kind[0]].message("." + kind[0])
            yield kind, samples[kind[0]].broken(data) if count % 2 else data

    read = refused = wrong = long_tags = 0
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        all_cases = list(cases())
        for (kind, data), (what, was_read) in zip(all_cases, pool.map(check, all_cases)):
            read, refused = read + was_read, refused + (not was_read)
            if what is LONG_TAG:
                long_tags += 1
            elif what:
                wrong += 1
                if wrong <= 20:
                    print(f"{what} {kind[0]} {data.hex()}")
    print(f"{len(all_cases)} cases: both read {read} and refused {refused}, but {wrong} differ, besides "
          f"{long_tags} where a tag may be too long")
    sys.exit(wrong != 0)


main()
