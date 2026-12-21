"""Writes the specs of a library: what each message writes, and what a field makes of it."""

HEAD = """-- Made from .proto files by rattle_proto_library. Don't edit it.
from Prim.Native.Nat use suc, zero
from Rattle.protobuf.specs.Fields use Field, Item, Value
use Rattle.protobuf.specs.Fields as fields
from Rattle.protobuf.specs.Messages use merged, nested
from Rattle.protobuf.specs.Pairs use of_pair, to_pair
from Rattle.protobuf.specs.Readings use Reading, mapped, settled
use Rattle.protobuf.specs.Scalars as scalars
use Rattle.protobuf.specs.Shapes as shapes
from RattleGenerated.Prelude use Bool, None, Option, Some, ℕ, ℤ
from native.Bool use eqb
from RattleIeee.Float use Float
from std.Bool use cond
from std.List use List, [], ◌++◌, ◌∷◌
"""


class Specs:
    def __init__(self, library):
        self.library = library

    def of(self, message, what):
        """A name of a message's specs, such as `Point-wire`."""
        at = "" if message.crate == self.library.crate else f"{message.crate}-specs."
        return f"{at}{message.name}-{what}"

    def value_of(self, item):
        if item.scalar:
            return f"scalars.of_{item.scalar[2]}"
        return f"(λ it. fields.bytes ({self.of(item.message, 'wire')} it))"

    def blank(self, item):
        return f"scalars.no_{item.scalar[2]}" if item.scalar else self.of(item.message, "empty")

    def read_from(self, item, inside):
        if item.scalar:
            return f"(λ _. scalars.to_{item.scalar[2]})"
        if inside and item.message in self.ring:
            return f"inside-{item.message.name}"
        return f"(nested {self.of(item.message, 'step')} depth)"

    def values(self, field):
        its = self.value_of(field.item)
        return f"(of_pair {self.value_of(field.key)} {its})" if field.shape == "map" else its

    def items(self, field, it):
        shape = {"map": "list", "loose": "list", "member": "one"}.get(field.shape, field.shape)
        if field.shape == "oneof":
            return f"{field.type}-items {it}"
        out = f" scalars.out_{field.item.scalar[2]}" if shape == "single" else ""
        return f"shapes.{shape} {self.values(field)}{out} {field.number} {it}"

    def reading(self, field, it, value):
        read = self.read_from(field.item, True)
        blank = self.blank(field.item)
        if field.shape == "single":
            return f"scalars.to_{field.item.scalar[2]} {value}"
        if field.shape == "maybe":
            return f"shapes.read_maybe {blank} {read} {it} {value}"
        if field.shape in ("packed", "loose"):
            return f"shapes.read_packed {self.kind(field.item)} {blank} {read} {it} {value}"
        if field.shape == "map":
            key = self.read_from(field.key, True)
            pair = f"(to_pair depth {key} {read})"
            return f"shapes.read_list ({self.blank(field.key)}, {blank}) {pair} {it} {value}"
        return f"shapes.read_list {blank} {read} {it} {value}"

    def kind(self, item):
        return {"fixed32": 5, "sfixed32": 5, "float": 5, "fixed64": 1, "sfixed64": 1, "double": 1}.get(item.scalar[2], 0)

    def text(self):
        library = self.library
        out = [HEAD]
        crates = sorted({it.crate for message in library.own for it in message.reaches if it.crate != library.crate})
        out += [f"use Rattle.{crate}.specs as {crate}-specs\n" for crate in crates]
        for crate in crates:
            names = sorted({it.name for message in library.own for it in message.reaches if it.crate == crate})
            out.append(f"from Rattle.{crate}.types use {', '.join(names)}\n")
        types, cases = [], []
        for message in library.own:
            types.append(message.name)
            for field in message.fields:
                if field.shape == "oneof":
                    types.append(field.type)
        if types:
            out.append(f"from Rattle.{library.crate}.types use {', '.join(types)}\n")
        out.append(f"use Rattle.{library.crate}.types as types\n")
        out.append("\npub from Rattle.protobuf.specs.Fields use capped, records\n")
        done = set()
        for message in in_order(library.own):
            if message in done:
                continue
            ring = [message] + [it for it in library.own if it in message.ring and it is not message]
            done.update(ring)
            out.append(self.ring_text(ring) if message.ring else self.message_text(message))
        return "".join(out)

    def oneof_text(self, field):
        lines = "\n".join(
            f"{field.type}-items (Some (types.{field.type}.{it.name} it)) = {self.items(it, 'it')}" for it in field.members
        )
        return f"""
abbrev pub {field.type}-items : Option {field.type} → List Item
{field.type}-items None = []
{lines}
"""

    def wire(self, message):
        parts = "".join(f"fields.records ({self.items(it, f'it.{it.name}')}) ++ (" for it in message.fields)
        return f"{parts}it.unknown_fields{')' * len(message.fields)}"

    def empty(self, message):
        values = []
        for field in message.fields:
            if field.shape in ("oneof", "maybe"):
                values.append(f"{field.name} = None")
            elif field.shape == "single":
                values.append(f"{field.name} = {self.blank(field.item)}")
            else:
                values.append(f"{field.name} = []")
        return "; ".join(values + ["unknown_fields = []"])

    def step(self, message):
        kept = "(record it { unknown_fields = it.unknown_fields ++ field.raw })"
        lines, count = [], 0
        for field in message.fields:
            for each in field.members if field.shape == "oneof" else [field]:
                if field.shape == "oneof":
                    case = f"types.{field.type}.{each.name}"
                    read = f"scalars.to_{each.item.scalar[2]} field.value" if each.item.scalar else (
                        f"{self.read_from(each.item, True)} ({field.type}-{each.name}-in it.{field.name}) field.value"
                    )
                    put = f"(λ new. record it {{ {field.name} = Some ({case} new) }})"
                else:
                    read = self.reading(field, f"it.{field.name}", "field.value")
                    put = f"(λ new. record it {{ {field.name} = new }})"
                lines.append(f"    cond (eqb field.number {each.number}) (settled {kept}\n        {put}\n        ({read})) (\n")
                count += 1
        return "".join(lines) + f"    Some {kept}{')' * count}"

    def currents(self, message):
        out = ""
        for field in message.fields:
            if field.shape == "oneof":
                for it in [it for it in field.members if it.item.message]:
                    name = f"{field.type}-{it.name}-in"
                    its = self.type_of(it.item)
                    other = "" if len(field.members) == 1 else f"{name} (Some _) = {self.blank(it.item)}\n"
                    out += (
                        f"\nabbrev pub {name} : Option {field.type} → {its}\n{name} None = {self.blank(it.item)}\n"
                        f"{name} (Some (types.{field.type}.{it.name} it)) = it\n{other}"
                    )
        return out

    def type_of(self, item):
        if item.message:
            return item.message.name
        return {"f64": "Float", "f32": "Float", "bool": "Bool", "String": "(List ℕ)", "Vec<u8>": "(List ℕ)"}.get(
            item.scalar[0], "ℤ" if item.scalar[0][0] == "i" else "ℕ"
        )

    def message_text(self, message):
        name, self.ring = message.name, set()
        oneofs = "".join(self.oneof_text(field) for field in message.fields if field.shape == "oneof")
        return f"""
-- `{message.proto}`
{oneofs}
abbrev pub {name}-empty : {name}
{name}-empty = record {{ {self.empty(message)} }}

abbrev pub {name}-wire : {name} → List ℕ
{name}-wire it = {self.wire(message)}
{self.currents(message)}
-- `depth` is how deeply messages in this field may nest.
abbrev pub {name}-step : (depth : ℕ) → {name} → Field → Option {name}
{name}-step depth it field =
{self.step(message)}
"""

    def ring_text(self, ring):
        raise NotImplementedError


def in_order(messages):
    """Each message after those that it holds."""
    out, seen = [], set()

    def add(message):
        if message in seen or message not in messages:
            return
        seen.add(message)
        for it in message.reaches:
            add(it)
        out.append(message)

    for message in messages:
        add(message)
    return out
