"""Writes the specs of a library: what each message writes, and what a field makes of it."""

import re

from model import camel

HEAD = """-- Made from .proto files by rattle_proto_library. Don't edit it.
from Prim.Native.Nat use suc, zero
from Rattle.protobuf.specs.Fields use Field, Item, Value
use Rattle.protobuf.specs.Fields as fields
from Rattle.protobuf.specs.Messages use merged
pub from Rattle.protobuf.specs.Messages use nested
from Rattle.protobuf.specs.Pairs use of_pair, to_pair
from Rattle.protobuf.specs.Readings use Reading, mapped, other, settled
use Rattle.protobuf.specs.Scalars as scalars
use Rattle.protobuf.specs.Shapes as shapes
from RattleGenerated.Prelude use Bool, None, Option, Some, ℕ, ℤ, ◌≡◌
from native.Bool use eqb
from RattleIeee.Float use Float
from std.Bool use cond
from std.List use List, [], ◌++◌, ◌∷◌
"""


class Specs:
    def __init__(self, library, here=""):
        """`here` goes before the names of this library's own specs, as `specs.` does in another file."""
        self.library, self.here, self.ring = library, here, set()

    def of(self, message, what):
        """A name of a message's specs, such as `Point-wire`."""
        at = self.here if message.crate == self.library.crate else f"{message.crate}-specs."
        return f"{at}{message.name}-{what}"

    def value_of(self, item):
        if item.scalar:
            return f"scalars.of_{item.scalar[2]}"
        return f"(λ (it : {self.type_of(item)}). fields.bytes ({self.of(item.message, 'wire')} it))"

    def applied(self, item, it):
        """The value that stands for `it`, with no λ in the way of a recursion."""
        if item.scalar:
            return f"scalars.of_{item.scalar[2]} {it}"
        return f"fields.bytes ({self.of(item.message, 'wire')} {it})"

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
            return f"{self.here}{field.type}-items {it}"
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
        out += [f"use Rattle.{crate}.types as {crate}-types\n" for crate in crates]
        copies = self.copies()
        if copies:
            out.append(f"from Rattle.{library.crate}.types use {', '.join(copies)}\n")
        out.append(f"use Rattle.{library.crate}.types as types\n")
        out.append("\npub mod Rounds\n\npub from Rattle.protobuf.specs.Fields use capped, field_seen, records\n")
        out.append("pub from Rattle.protobuf.specs.Readings use same_slot\n")
        done = set()
        for message in in_order(library.own):
            if message in done:
                continue
            ring = [it for it in library.own if it is message or it in message.ring]
            done.update(ring)
            out.append(self.ring_text(ring) if message.ring else self.message_text(message))
        out += [self.service(path, service) for path, service in library.services]
        return with_types(library, "".join(out))

    def service(self, path, service):
        name = service.name
        paths = "".join(
            f"{name}-path types.{name}Call.{camel(method.name)} = [ {', '.join(str(it) for it in f'/{path}/{method.name}'.encode())} ]\n" for method in service.method
        )
        return f"""
-- The paths of `{path}`, as bytes.
abbrev pub {name}-path : types.{name}Call → List ℕ
{paths}
abbrev pub {name}-HasNo : List ℕ → Type 0
{name}-HasNo path = (which : types.{name}Call) → ¬ ({name}-path which ≡ path)

abbrev pub {name}-Is : List ℕ → Option types.{name}Call → Type 0
{name}-Is path (Some which) = {name}-path which ≡ path
{name}-Is path None = {name}-HasNo path

-- There is an answer just if the service has the path.
abbrev pub {name}-Answers : {{A : Type 0}} → List ℕ → Option A → Type 0
{name}-Answers path (Some _) = (which : types.{name}Call) × ({name}-path which ≡ path)
{name}-Answers path None = {name}-HasNo path
"""

    def oneof_text(self, field):
        lines = "\n".join(
            f"{field.type}-items (Some (types.{field.type}.{it.name} it)) = {self.items(it, 'it')}" for it in field.members
        )
        return f"""
abbrev pub {field.type}-items : Option types.{field.type} → List Item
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
        if message.parts():
            return (
                f"    settled (record it {{ unknown_fields = it.unknown_fields ++ field.raw }}) (λ new. new)\n"
                f"      ({message.name}-take-1 depth it field)"
            )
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

    def case(self, field, it):
        ring = [message for message in self.library.own if message in self.ring]
        in_ring = self.ring and self.in_ring(field, ring)
        return self.constructor(field.type, ring, it.name) if in_ring else f"types.{field.type}.{it.name}"

    def currents(self, message):
        out = ""
        for field in message.fields:
            if field.shape == "oneof":
                for it in [it for it in field.members if it.item.message]:
                    name = f"{field.type}-{it.name}-in"
                    its = self.type_of(it.item)
                    other = "" if len(field.members) == 1 else f"{name} (Some _) = {self.blank(it.item)}\n"
                    out += (
                        f"\nabbrev pub {name} : Option types.{field.type} → {its}\n{name} None = {self.blank(it.item)}\n"
                        f"{name} (Some ({self.case(field, it)} it)) = it\n{other}"
                    )
        return out

    def type_of(self, item):
        if item.message:
            crate = item.message.crate
            return f"{'' if crate == self.library.crate else crate + '-'}types.{item.message.name}"
        return {"f64": "Float", "f32": "Float", "bool": "Bool", "String": "(List ℕ)", "Vec<u8>": "(List ℕ)"}.get(
            item.scalar[0], "ℤ" if item.scalar[0][0] == "i" else "ℕ"
        )

    def parts_text(self, message):
        """The parts of a message with many fields, which a function each writes and reads."""
        out, name = "", message.name
        for at, part in reversed(list(enumerate(message.parts(), 1))):
            others = f"{name}-take-{at + 1} depth it field" if at < len(message.parts()) else "other"
            wire = "".join(f"fields.records ({self.items(it, f'it.{it.name}')}) ++ (" for it in part)
            out += f"""
-- What part {at} of the fields writes, and what it and the parts after it make of a field.
unfoldable pub {name}-part-{at} : types.{name} → List ℕ
{name}-part-{at} it = {wire}[]{')' * len(part)}

unfoldable pub {name}-take-{at} : (depth : ℕ) → types.{name} → Field → Reading types.{name}
{name}-take-{at} depth it field =
"""
            count = 0
            for field in part:
                for each in field.members if field.shape == "oneof" else [field]:
                    if field.shape == "oneof":
                        read = f"scalars.to_{each.item.scalar[2]} field.value" if each.item.scalar else (
                            f"{self.read_from(each.item, True)} ({field.type}-{each.name}-in it.{field.name}) field.value"
                        )
                        put = f"(λ new. record it {{ {field.name} = Some (types.{field.type}.{each.name} new) }})"
                    else:
                        read = self.reading(field, f"it.{field.name}", "field.value")
                        put = f"(λ new. record it {{ {field.name} = new }})"
                    out += f"    cond (eqb field.number {each.number}) (mapped {put}\n        ({read})) (\n"
                    count += 1
            out += f"    {others}{')' * count}\n"
        return out

    def message_text(self, message):
        name, self.ring = message.name, set()
        oneofs = "".join(self.oneof_text(field) for field in message.fields if field.shape == "oneof")
        return f"""
-- `{message.proto}`
{oneofs}
abbrev pub {name}-empty : types.{name}
{name}-empty = record {{ {self.empty(message)} }}

abbrev pub {name}-wire : types.{name} → List ℕ
{name}-wire it = {self.wire(message)}
{self.currents(message)}{self.parts_text(message)}
-- `depth` is how deeply messages in this field may nest.
abbrev pub {name}-step : (depth : ℕ) → types.{name} → Field → Option types.{name}
{name}-step depth it field =
{self.step(message)}
"""

    def all_copies(self):
        """Each field whose type has a copy in its ring, and that copy."""
        for message in self.library.own:
            ring = [it for it in self.library.own if it in message.ring]
            for field in message.fields:
                copy = self.copy(message, field, ring) if ring else None
                if copy:
                    yield message, field, copy

    def copies(self):
        """What the specs name of each copy."""
        names = []
        for _, field, copy in self.all_copies():
            one = copy.endswith("-option")
            its = [copy] + [f"{copy}-{end}" for end in ("none some" if one else "nil cons").split() + ["view", "back"]]
            if field.shape == "map":
                its.append(copy.removesuffix("-list") + "-make")
            names += [name for name in its if name not in names]
        return names

    # ---- Messages that hold themselves

    # AnTT's data types can't recur inside a list, an option or a pair, so such a message has a copy of each, whose
    # `-view` is the usual type and whose `-back` is the way back.

    def constructor(self, name, ring, case="make"):
        """A constructor's full name. One that several types of the ring have goes by its type too."""
        names = ["make" for _ in ring]
        for message in ring:
            for field in message.fields:
                if field.shape == "oneof" and self.in_ring(field, ring):
                    names += [it.name for it in field.members]
        return f"types.{name}.{name}::{case}" if names.count(case) > 1 else f"types.{name}.{case}"

    @staticmethod
    def in_ring(field, ring):
        members = field.members if field.shape == "oneof" else [field]
        return any(it.item.message in ring for it in members)

    def copy(self, message, field, ring):
        """The name of a field's copy, or None if it has its usual type."""
        if not self.in_ring(field, ring):
            return None
        if field.shape == "oneof":
            return f"{field.type}-option"
        if field.shape == "map":
            pairs = [it for it in message.fields if it.shape == "map" and self.in_ring(it, ring)]
            count = pairs.index(field) + 1
            return f"{message.name}-pair{f'-{count}' if count > 1 else ''}-list"
        return f"{field.item.message.name}-{'option' if field.shape == 'maybe' else 'list'}"

    def ring_text(self, ring):
        self.ring = set(ring)
        names, blocks, steps, copies = [message.name for message in ring], [], [], {}
        out = "".join(f"\n-- `{message.proto}`" for message in ring) + "\n"
        for message in ring:
            name, fields = message.name, message.fields
            con = self.constructor(name, ring)
            binders = " ".join([f"its-{it.name}" for it in fields] + ["its-unknown_fields"])
            parts = []
            for field in fields:
                parts.append(f"fields.records ({self.ring_items(message, field, ring)}) ++ (")
                copy = self.copy(message, field, ring)
                if copy:
                    copies[copy] = (message, field)
            blocks.append(
                f"  pub {name}-wire : types.{name} → List ℕ\n  {name}-wire ({con} {binders}) =\n"
                f"      {''.join(parts)}its-unknown_fields{')' * len(fields)}\n"
            )
        for copy, (message, field) in copies.items():
            blocks.append(self.copy_items(copy, field, ring))
        out += "\nabbrev mutual\n" + "\n".join(blocks)
        out += "\n" + "\n".join(self.empty_text(message, ring) for message in ring)
        for message in ring:
            for field in message.fields:
                if field.shape == "oneof" and not self.in_ring(field, ring):
                    out = self.oneof_text(field) + out
                elif field.shape == "oneof":
                    name = field.type
                    out += f"\nabbrev pub {name}-items : Option types.{name} → List Item\n"
                    out += f"{name}-items it = {name}-option-items ({name}-option-back it)\n"
            out += self.currents(message)
        insides = " ".join(f"inside-{name}" for name in names)
        types = "".join(f"(types.{name} → Value → Reading types.{name}) → " for name in names)
        for message in ring:
            name = message.name
            con = self.constructor(name, ring)
            binders = " ".join([f"its-{it.name}" for it in message.fields] + ["its-unknown_fields"])
            if message.parts():
                out += f"\nabbrev pub {name}-unknown : types.{name} → List ℕ\n{name}-unknown ({con} {binders}) = its-unknown_fields\n"
            for at, part in reversed(list(enumerate(message.parts(), 1))):
                insides = " ".join(f"inside-{it.name}" for it in ring)
                whole = f"({con} {binders})"
                others = f"{name}-take-{at + 1} {insides} depth {whole} field" if at < len(message.parts()) else "other"
                wire = "".join(f"fields.records ({self.ring_items(message, it, ring)}) ++ (" for it in part)
                out += f"""
-- What part {at} of the fields writes, and what it and the parts after it make of a field.
unfoldable pub {name}-part-{at} : types.{name} → List ℕ
{name}-part-{at} ({con} {binders}) = {wire}[]{')' * len(part)}

unfoldable pub {name}-take-{at} : {types}(depth : ℕ) → types.{name} → Field → Reading types.{name}
{name}-take-{at} {insides} depth ({con} {binders}) field =
{self.ring_step(message, ring, part, others)}
"""
            out += f"""
-- What a field makes of a message, where the first arguments say what a value makes of those inside it.
abbrev pub {name}-with : {types}(depth : ℕ) → types.{name} → Field → Option types.{name}
{name}-with {insides} depth ({con} {binders}) field =
{self.ring_step(message, ring)}
"""
        blocks = []
        for name in names:
            zeros = " ".join(f"(nested (λ _ it _. Some it) zero)" for _ in names)
            sucs = " ".join(f"(nested (λ _. {it}-step depth) (suc depth))" for it in names)
            blocks.append(
                f"  pub {name}-step : (depth : ℕ) → types.{name} → Field → Option types.{name}\n"
                f"  {name}-step zero = {name}-with {zeros} zero\n  {name}-step (suc depth) = {name}-with {sucs} (suc depth)\n"
            )
        return out + "\n-- `depth` is how deeply messages in this field may nest.\nabbrev mutual\n" + "\n".join(blocks)

    def copy_items(self, copy, field, ring):
        if field.shape == "oneof":
            lines = "".join(
                f"  {copy}-items ({copy}-some ({self.constructor(field.type, ring, it.name)} it)) = "
                f"[ ({it.number}, {self.applied(it.item, 'it')}) ]\n"
                for it in field.members
            )
            return f"  pub {copy}-items : {copy} → List Item\n  {copy}-items {copy}-none = []\n{lines}"
        wire = f"fields.bytes ({field.item.message.name}-wire it)"
        if field.shape == "maybe":
            return (
                f"  pub {copy}-items : (number : ℕ) → {copy} → List Item\n  {copy}-items _ {copy}-none = []\n"
                f"  {copy}-items number ({copy}-some it) = [ (number, {wire}) ]\n"
            )
        if field.shape == "map":
            pair = copy.removesuffix("-list")
            entry = f"fields.bytes (fields.records [ (1, {self.value_of(field.key)} key), (2, {wire}) ])"
            return (
                f"  pub {copy}-items : {copy} → List Item\n  {copy}-items {copy}-nil = []\n"
                f"  {copy}-items ({copy}-cons ({pair}-make key it) rest) = ({field.number}, {entry}) ∷ {copy}-items rest\n"
            )
        return (
            f"  pub {copy}-items : (number : ℕ) → {copy} → List Item\n  {copy}-items _ {copy}-nil = []\n"
            f"  {copy}-items number ({copy}-cons it rest) = (number, {wire}) ∷ {copy}-items number rest\n"
        )

    def empty_text(self, message, ring):
        values = []
        for field in message.fields:
            copy = self.copy(message, field, ring)
            if copy:
                values.append(f"{copy}-none" if field.shape in ("oneof", "maybe") else f"{copy}-nil")
            elif field.shape in ("oneof", "maybe"):
                values.append("None")
            else:
                values.append(self.blank(field.item) if field.shape == "single" else "[]")
        con = self.constructor(message.name, ring)
        return f"abbrev pub {message.name}-empty : types.{message.name}\n{message.name}-empty = {con} {' '.join(values)} []\n"

    def ring_items(self, message, field, ring):
        copy, it = self.copy(message, field, ring), f"its-{field.name}"
        if not copy:
            return self.items(field, it)
        copy = f"{self.here}{copy}"
        return f"{copy}-items {it}" if field.shape in ("oneof", "map") else f"{copy}-items {field.number} {it}"

    def ring_step(self, message, ring, part=None, others=None):
        """What a field makes of a message, or of a part of its fields."""
        con = self.constructor(message.name, ring)
        names = [f"its-{it.name}" for it in message.fields] + ["its-unknown_fields"]

        def put(name, value):
            return f"({con} {' '.join(value if it == name else it for it in names)})"

        kept = put("its-unknown_fields", "(its-unknown_fields ++ field.raw)")
        lines, count = [], 0
        if message.parts() and not part:
            insides = " ".join(f"inside-{it.name}" for it in ring)
            whole = f"({con} {' '.join(names)})"
            return f"    settled {kept} (λ new. new)\n      ({message.name}-take-1 {insides} depth {whole} field)"
        settles, end = ("mapped", others) if part else (f"settled {kept}", f"Some {kept}")
        for field in part or message.fields:
            copy = self.copy(message, field, ring)
            name = f"its-{field.name}"
            now = f"({copy}-view {name})" if copy else name
            for each in field.members if field.shape == "oneof" else [field]:
                if field.shape == "oneof":
                    read = f"scalars.to_{each.item.scalar[2]} field.value" if each.item.scalar else (
                        f"{self.read_from(each.item, True)} ({field.type}-{each.name}-in {now}) field.value"
                    )
                    case = self.constructor(field.type, ring, each.name) if copy else f"types.{field.type}.{each.name}"
                    new = f"({copy}-some ({case} new))" if copy else f"(Some ({case} new))"
                else:
                    read = self.reading(field, now, "field.value")
                    new = f"({copy}-back new)" if copy else "new"
                lines.append(
                    f"    cond (eqb field.number {each.number}) ({settles}\n        (λ new. {put(name, new)})\n"
                    f"        ({read})) (\n"
                )
                count += 1
        return "".join(lines) + f"    {end}{')' * count}"


def with_types(library, text):
    """The text with the right names of types that share theirs with a variant."""
    crates = {library.crate: "types"} | {it.crate: f"{it.crate}-types" for own in library.own for it in own.reaches if it.crate != library.crate}
    for crate, module in crates.items():
        for name in library.hidden(crate):
            text = re.sub(rf"(?<![\w-]){module}\.{name}(?=[\s).]|$)", f"{module}.{name}-Type", text)
    return text


def in_order(messages):
    """Each message after those that it holds, and the ones of a ring together."""
    out, seen = [], set()

    def add(message):
        if message in seen or message not in messages:
            return
        ring = [it for it in messages if it is message or it in message.ring]
        seen.update(ring)
        for one in ring:
            for it in one.reaches:
                add(it)
        out.extend(ring)

    for message in messages:
        add(message)
    return out
