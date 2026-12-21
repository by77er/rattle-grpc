"""Just enough of the Protobuf wire format to read what protoc sends a plugin, and to answer it."""


def varint(data, at):
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, at
        shift += 7


def fields(data):
    """Each field's number and value: an integer, or bytes."""
    at = 0
    while at < len(data):
        tag, at = varint(data, at)
        kind = tag & 7
        if kind == 0:
            value, at = varint(data, at)
        elif kind == 2:
            size, at = varint(data, at)
            value, at = data[at : at + size], at + size
        else:
            size = {1: 8, 5: 4}[kind]
            value, at = int.from_bytes(data[at : at + size], "little"), at + size
        yield tag >> 3, value


class Message:
    """A message of descriptor.proto. NAMES gives a field's name and how to read it, by its number."""

    NAMES = {}

    def __init__(self, data=b""):
        for name, reads, many in self.NAMES.values():
            setattr(self, name, [] if many else (reads(b"") if reads is text else 0 if reads is int else None))
        for number, value in fields(data):
            if number in self.NAMES:
                name, reads, many = self.NAMES[number]
                value = reads(value)
                if many:
                    getattr(self, name).append(value)
                else:
                    setattr(self, name, value)


def text(value):
    return value.decode()


def one(name, reads):
    return name, reads, False


def many(name, reads):
    return name, reads, True


class FieldOptions(Message):
    NAMES = {2: one("packed", int)}

    def __init__(self, data=b""):
        super().__init__(data)
        if all(number != 2 for number, _ in fields(data)):
            self.packed = None


class Field(Message):
    NAMES = {
        1: one("name", text),
        3: one("number", int),
        4: one("label", int),
        5: one("type", int),
        6: one("type_name", text),
        8: one("options", FieldOptions),
        9: one("oneof_index", int),
        17: one("proto3_optional", int),
    }

    def __init__(self, data=b""):
        super().__init__(data)
        self.in_oneof = any(number == 9 for number, _ in fields(data))


class EnumValue(Message):
    NAMES = {1: one("name", text), 2: one("number", int)}

    def __init__(self, data=b""):
        super().__init__(data)
        self.number = (self.number + 2**31) % 2**32 - 2**31


class Enum(Message):
    NAMES = {1: one("name", text), 2: many("value", EnumValue)}


class MessageOptions(Message):
    NAMES = {7: one("map_entry", int)}


class Oneof(Message):
    NAMES = {1: one("name", text)}


class Descriptor(Message):
    NAMES = {
        1: one("name", text),
        2: many("field", Field),
        4: many("enum_type", Enum),
        7: one("options", MessageOptions),
        8: many("oneof_decl", Oneof),
    }


Descriptor.NAMES[3] = many("nested_type", Descriptor)


class Method(Message):
    NAMES = {
        1: one("name", text),
        2: one("input_type", text),
        3: one("output_type", text),
        5: one("client_streaming", int),
        6: one("server_streaming", int),
    }


class Service(Message):
    NAMES = {1: one("name", text), 2: many("method", Method)}


class File(Message):
    NAMES = {
        1: one("name", text),
        2: one("package", text),
        3: many("dependency", text),
        4: many("message_type", Descriptor),
        5: many("enum_type", Enum),
        6: many("service", Service),
        12: one("syntax", text),
    }


class Request(Message):
    NAMES = {1: many("file_to_generate", text), 2: one("parameter", text), 15: many("proto_file", File)}


def written(number, value):
    """A field of an answer: a number, a text or bytes."""
    if isinstance(value, int):
        return _varint(number << 3) + _varint(value)
    if isinstance(value, str):
        value = value.encode()
    return _varint(number << 3 | 2) + _varint(len(value)) + value


def _varint(value):
    out = bytearray()
    while value >= 128:
        out.append(value & 127 | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def response(files, error=None):
    if error is not None:
        return written(1, error)
    out = written(2, 1)  # FEATURE_PROTO3_OPTIONAL
    for name, content in files.items():
        out += written(15, written(1, name) + written(15, content))
    return out
