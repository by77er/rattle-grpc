"""What the .proto files say, with the names that it gets in Rattle."""

import re

KEYWORDS = set(
    """as async await axiom break const continue crate dyn else enum ensures extern false final fn for ghost if impl in
    let loop match mod move mut pub pin ref requires return self Self static struct super trait true type unsafe use
    where while abstract become box do macro override priv try typeof unsized virtual yield union spec prove result
    args data record abbrev unfoldable unfolding elim open instance axiom from hiding renaming""".split()
)

# A type's number in descriptor.proto: its Rattle type, its codec, the name of its specs, and whether it can be packed.
SCALARS = {
    1: ("f64", "Double", "double", True),
    2: ("f32", "Float", "float", True),
    3: ("i64", "Int64", "int64", True),
    4: ("u64", "UInt64", "uint64", True),
    5: ("i32", "Int32", "int32", True),
    6: ("u64", "Fixed64", "fixed64", True),
    7: ("u32", "Fixed32", "fixed32", True),
    8: ("bool", "Boolean", "bool", True),
    9: ("String", "Text", "string", False),
    12: ("Vec<u8>", "Bytes", "bytes", False),
    13: ("u32", "UInt32", "uint32", True),
    14: ("i32", "Int32", "int32", True),
    15: ("i32", "SFixed32", "sfixed32", True),
    16: ("i64", "SFixed64", "sfixed64", True),
    17: ("i32", "SInt32", "sint32", True),
    18: ("i64", "SInt64", "sint64", True),
}
MESSAGE, REPEATED = 11, 3


class Unsupported(Exception):
    pass


def snake(name):
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name).lower()
    name = re.sub(r"_+", "_", name).strip("_") or "field"
    if name[0].isdigit():
        name = "field_" + name
    return name + "_" if name in KEYWORDS else name


def camel(name):
    out = "".join(part[:1].upper() + part[1:] for part in name.split("_"))
    return out if out[:1].isalpha() else "N" + out


def unique(names):
    """The names, with a number after each that came before."""
    seen, out = set(), []
    for name in names:
        new, count = name, 1
        while new in seen:
            count += 1
            new = f"{name}_{count}"
        seen.add(new)
        out.append(new)
    return out


class Item:
    """The type of one item: a scalar or a message."""

    def __init__(self, library, field):
        self.message = None
        if field.type == MESSAGE:
            self.message = library.messages[field.type_name]
            self.scalar = None
        elif field.type in SCALARS:
            self.scalar = SCALARS[field.type]
        else:
            raise Unsupported(f"field {field.name}: groups aren't in proto3")


class Field:
    """A field on its own. `shape` is single, maybe, list, packed or map, or `member` for one of a oneof."""

    def __init__(self, library, raw, name, shape):
        self.name, self.number, self.shape, self.proto = name, raw.number, shape, raw.name
        self.key = None
        if shape == "map":
            key, value = library.raw[raw.type_name].field
            self.key, self.item = Item(library, key), Item(library, value)
        else:
            self.item = Item(library, raw)
        self.boxed = False


class Oneof:
    shape = "oneof"

    def __init__(self, name, type_name, members):
        self.name, self.type, self.members = name, type_name, members
        self.number = min(member.number for member in members)


class Message:
    def __init__(self, name, proto, crate):
        self.name, self.proto, self.crate = name, proto, crate
        self.fields, self.reaches, self.ring = [], [], set()

    def parts(self):
        """The fields in groups, if there are too many for one function's proof."""
        def goals(field):
            return len(field.members) if field.shape == "oneof" else 1

        if sum(map(goals, self.fields)) <= 40:
            return []
        parts, size = [[]], 0
        for field in self.fields:
            if parts[-1] and size + goals(field) > 10:
                parts, size = parts + [[]], 0
            parts[-1].append(field)
            size += goals(field)
        return parts

    def scalars(self):
        """Each numbered field, also those in a oneof."""
        for field in self.fields:
            yield from field.members if field.shape == "oneof" else [field]


class Library:
    def __init__(self, request, crate, crates):
        """`crates` gives the crate of each .proto file that this one doesn't make."""
        self.crate, self.raw, self.messages, self.enums, self.services = crate, {}, {}, [], []
        self.own = []
        mine = set(request.file_to_generate)
        for file in request.proto_file:
            if file.syntax != "proto3":
                raise Unsupported(f"{file.name}: only proto3 is supported")
            its_crate = crate if file.name in mine else crates.get(file.name)
            if its_crate is None:
                raise Unsupported(f"{file.name}: no rattle_proto_library in `deps` has this file")
            scope = "." + file.package if file.package else ""
            for enum in file.enum_type:
                self._enum(enum, enum.name, its_crate)
            for message in file.message_type:
                self._declare(message, scope, "", its_crate)
        for proto, message in self.messages.items():
            self._fill(message, self.raw[proto])
        self.own = [message for message in self.messages.values() if message.crate == crate]
        self._find_rings()
        for file in request.proto_file:
            if file.name in mine:
                package = file.package + "." if file.package else ""
                self.services += [(package + service.name, service) for service in file.service]
        names = [it.name for it in self.own] + [name for name, _ in self.enums]
        names += [field.type for it in self.own for field in it.fields if field.shape == "oneof"]
        names += [service.name for _, service in self.services]
        twice = {name for name in names if names.count(name) > 1}
        if twice:
            raise Unsupported(f"several types would be named {', '.join(sorted(twice))}: put them in libraries of their own")

    def hidden(self, crate):
        """The messages of a crate that have the name of a oneof's field in it. The logic then has the type as `NAME-Type`."""
        its = [message for message in self.messages.values() if message.crate == crate]
        cases = {it.name for message in its for field in message.fields if field.shape == "oneof" for it in field.members}
        return [message.name for message in its if message.name in cases]

    def _enum(self, enum, name, crate):
        if crate == self.crate:
            self.enums.append((name, enum))

    def _declare(self, raw, scope, outer, crate):
        proto, name = f"{scope}.{raw.name}", outer + raw.name
        self.raw[proto] = raw
        if raw.options and raw.options.map_entry:
            return
        self.messages[proto] = Message(name, proto[1:], crate)
        for enum in raw.enum_type:
            self._enum(enum, f"{name}_{enum.name}", crate)
        for nested in raw.nested_type:
            self._declare(nested, proto, name + "_", crate)

    def _fill(self, message, raw):
        members = {}
        for field in raw.field:
            if field.in_oneof and not field.proto3_optional:
                members.setdefault(field.oneof_index, []).append(field)
        plain = [field for field in raw.field if not field.in_oneof or field.proto3_optional]
        names = [snake(field.name) for field in plain] + [snake(raw.oneof_decl[index].name) for index in members]
        names = unique(["unknown_fields"] + names)[1:]
        for field, name in zip(plain, names):
            entry = self.raw.get(field.type_name) if field.type == MESSAGE else None
            if entry and entry.options and entry.options.map_entry:
                shape = "map"
            elif field.label == REPEATED:
                can = field.type in SCALARS and SCALARS[field.type][3]
                packed = field.options.packed if field.options and field.options.packed is not None else 1
                shape = "packed" if can and packed else "loose" if can else "list"
            elif field.type == MESSAGE or field.proto3_optional:
                shape = "maybe"
            else:
                shape = "single"
            message.fields.append(Field(self, field, name, shape))
        for index, name in zip(members, names[len(plain) :]):
            cases = unique([camel(field.name) for field in members[index]])
            its = [Field(self, field, case, "member") for field, case in zip(members[index], cases)]
            message.fields.append(Oneof(name, f"{message.name}_{camel(raw.oneof_decl[index].name)}", its))
        message.fields.sort(key=lambda field: field.number)
        for field in message.scalars():
            if field.item.message and field.item.message not in message.reaches:
                message.reaches.append(field.item.message)

    def _find_rings(self):
        """Which messages hold themselves, through others too."""

        def reached(start):
            seen, todo = set(), list(start.reaches)
            while todo:
                message = todo.pop()
                if message not in seen:
                    seen.add(message)
                    todo += message.reaches
            return seen

        all_reached = {message: reached(message) for message in self.messages.values()}
        for message in self.messages.values():
            message.ring = {it for it in all_reached[message] if message in all_reached.get(it, ())}
            for field in message.scalars():
                field.boxed = field.shape in ("maybe", "member") and field.item.message in message.ring
