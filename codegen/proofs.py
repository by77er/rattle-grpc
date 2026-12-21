"""Writes the proofs of a library."""

from antt import Specs, with_types


class Proofs:
    def __init__(self, library):
        self.library = library

    def invariants(self):
        return "-- Made from .proto files by rattle_proto_library. Don't edit it.\n"

    def text(self):
        specs = Specs(self.library)
        lemmas, names, copies = [], [], []
        for message, field, copy in specs.all_copies():
            if field.shape not in ("list", "map") or copy in copies:
                continue
            copies.append(copy)
            name, item = f"{copy}-items-is", specs.type_of(field.item)
            values = specs.values(field)
            if field.shape == "map":
                item, number, given = f"({specs.type_of(field.key)} × {item})", "", ""
                first, spec = "(key, it)", field.number
            else:
                number, given, first, spec = "(number : ℕ) ", "number ", "it", "number"
            lemmas.append(f"""
pub {name} : {number}(its : List {item}) → specs.{copy}-items {given}(types.{copy}-back its) ≡ shapes.list {values} {spec} its
{name} {given}[] = refl
{name} {given}({first} ∷ rest) = grind ({name} {given}rest)
""")
            names += [name, f"types.{copy}-view-back"]
        head = """-- Made from .proto files by rattle_proto_library. Don't edit it.
from Rattle.core.specs.Lemmas.Auto use with_elements
from std.List use append-nil, append_assoc
"""
        if lemmas:
            head += f"""from Rattle.protobuf.specs.Fields use bytes
use Rattle.protobuf.specs.Fields as fields
from Rattle.protobuf.specs.Pairs use of_pair
use Rattle.protobuf.specs.Scalars as scalars
use Rattle.protobuf.specs.Shapes as shapes
use Rattle.{self.library.crate}.specs as specs
from Rattle.{self.library.crate}.specs use {", ".join(f"{it.name}-wire" for it in self.library.own)}
use Rattle.{self.library.crate}.types as types
from RattleGenerated.Prelude use Bool, ℕ, ℤ, ◌≡◌
from RattleIeee.Float use Float
from std.List use List, [], ◌∷◌
from std.Path use refl
"""
        rings = [message for message in self.library.own if message.ring]
        if rings:
            head += f"use Rattle.{self.library.crate}.specs.Rounds as rounds\n"
            names += [f"rounds.{message.name}-step-is" for message in rings]
        rules = ["with_elements", "append_assoc", "append-nil"] + names
        return with_types(self.library, head + "".join(lemmas)) + f"\npub ruleset default_tactic = ({', '.join(rules)})\n"
