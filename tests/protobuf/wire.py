"""Random messages in the wire format, from what protoc says of their types."""

import struct


def varint(value):
    out = bytearray()
    value &= 2**64 - 1
    while value >= 128:
        out.append(value & 127 | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def tag(number, kind):
    return varint(number << 3 | kind)


def sized(number, data):
    return tag(number, 2) + varint(len(data)) + data


VARINTS = {3, 4, 5, 8, 13, 14, 17, 18}
FIXED64, FIXED32 = {1, 6, 16}, {2, 7, 15}
STRING, MESSAGE, BYTES = 9, 11, 12
REPEATED = 3


class Samples:
    def __init__(self, files, random):
        self.types, self.random = {}, random
        for file in files:
            for message in file.message_type:
                self.declare(message, f".{file.package}")

    def declare(self, message, scope):
        self.types[f"{scope}.{message.name}"] = message
        for nested in message.nested_type:
            self.declare(nested, f"{scope}.{message.name}")

    def number(self, bits=64):
        random = self.random
        return random.choice([0, 1, 127, 128, 2**31 - 1, 2**31, 2**32 - 1, 2**32, 2**63, 2**64 - 1,
                              random.getrandbits(random.randint(1, 64))]) % 2**bits

    def text(self):
        return "".join(self.random.choice("aé\0語🎲 \n\"") for _ in range(self.random.randint(0, 6))).encode()

    def scalar(self, kind):
        """A value without its tag, for a type that can be packed."""
        if kind in VARINTS:
            return varint(self.number())
        if kind in FIXED64:
            return self.random.choice([bytes(8), struct.pack("<d", 1.5), self.number().to_bytes(8, "little")])
        return self.random.choice([bytes(4), struct.pack("<f", -0.0), self.number(32).to_bytes(4, "little")])

    def unknown(self, depth=3):
        number, kind = self.random.choice([90, 5000, 2**29 - 1]), self.random.choice([0, 1, 2, 3, 5])
        if kind == 3:
            inside = b"".join(self.unknown(depth - 1) for _ in range(self.random.randint(0, 2))) if depth else b""
            return tag(number, 3) + inside + tag(number, 4)
        its = {0: varint(self.number()), 1: self.number().to_bytes(8, "little"), 5: self.number(32).to_bytes(4, "little")}
        return tag(number, kind) + its[kind] if kind in its else sized(number, self.text())

    def field(self, field, depth):
        number, kind = field.number, field.type
        if kind == MESSAGE:
            return sized(number, self.message(field.type_name, depth - 1)) if depth else b""
        if kind in (STRING, BYTES):
            return sized(number, self.text() if kind == STRING else self.random.randbytes(self.random.randint(0, 5)))
        if field.label == REPEATED and self.random.random() < 0.6:
            return sized(number, b"".join(self.scalar(kind) for _ in range(self.random.randint(0, 4))))
        return tag(number, 0 if kind in VARINTS else 1 if kind in FIXED64 else 5) + self.scalar(kind)

    def message(self, name, depth=4):
        fields = self.types[name].field
        out = []
        for _ in range(self.random.choice([0, 1, 2, 3, 6, 12])):
            out.append(self.field(self.random.choice(fields), depth) if fields else b"")
        if self.random.random() < 0.15:
            out.append(self.unknown())
        self.random.shuffle(out)
        return b"".join(out)

    def broken(self, data):
        """The bytes after some small damage. They may still be a message."""
        data, random = bytearray(data), self.random
        for _ in range(random.choice([1, 1, 2, 4])):
            at = random.randint(0, len(data))
            how = random.randint(0, 5)
            if how == 0:
                del data[at:]
            elif how == 1:
                data[at:at] = random.randbytes(random.randint(1, 3))
            elif how == 2:
                del data[at : at + random.randint(1, 3)]
            elif how == 3 and at < len(data):
                data[at] ^= 1 << random.randint(0, 7)
            elif how == 4:
                data[at:at] = random.choice([b"\xff" * 9 + b"\x01", b"\x80\x80\x00", b"\x0b", b"\x0c", b"\x00", b"\xc0\x80",
                                             b"\x0b" * 101 + b"\x0c" * 101, b"\x12\xff\xff\xff\xff\x0f"])
            else:
                end = random.randint(at, len(data))
                data[at:at] = data[at:end]
        return bytes(data)
