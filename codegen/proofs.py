"""Writes the proofs of a library."""

from antt import Specs, with_types


class Proofs:
    def __init__(self, library):
        self.library = library

    def invariants(self):
        return "-- Made from .proto files by rattle_proto_library. Don't edit it.\n"

    def text(self):
        return """-- Made from .proto files by rattle_proto_library. Don't edit it.
pub mod Rules
pub from Rattle.CRATE.crate.proofs.Rules use default_tactic
pub mod Large
pub from Large use *
""".replace("CRATE", self.library.crate)

    def large(self):
        """The proofs of messages with many fields, whose functions are in parts."""
        out = """-- Made from .proto files by rattle_proto_library. Don't edit it.
from RattleGenerated.Prelude use ThisTarget
mod Large {𝓁} ⦃this_target : ThisTarget⦄ where
"""
        library = self.library
        messages = [message for message in library.own if message.parts()]
        if not messages:
            return out
        goals, texts = [], []
        for message in messages:
            name = message.name
            for at in range(1, len(message.parts()) + 1):
                for what, spec in (("put", "part"), ("size", "part"), ("merge", "take")):
                    goal = f"{what}_{name}_{at}-returns"
                    goals.append(goal)
                    texts.append(f"\npub {goal} : {goal}-goal\nunfolding specs.{name}-{spec}-{at}\n{goal} known = grind (default_tactic)\n")
            for what, proof in (
                ("put", f"grind (append_assoc) ∙ ap (λ its. known.args.out.old ++ its) (rounds.{name}-parts known.args.self.now)"),
                ("encoded_len", f"grind (length-append) ∙ ap (λ its. fields.capped (length its)) (rounds.{name}-parts known.args.self.now)"),
            ):
                goal = f"impl-message-Message-for-{name}-{what}-returns"
                goals.append(goal)
                texts.append(f"\npub {goal} : {goal}-goal\n{goal} known = {proof}\n")
        nl = ",\n    "
        out += f"""from Rattle.{library.crate}.crate.proofs.Rules use default_tactic
use Rattle.protobuf.specs.Fields as fields
from Rattle.{library.crate}.crate.needs {{𝓁}} use
    {nl.join(goal + '-goal' for goal in goals)}
use Rattle.{library.crate}.specs as specs
use Rattle.{library.crate}.specs.Rounds as rounds
from native.List use length, length-append
from std.List use ◌++◌, append_assoc
from std.Path use ap, ◌∙◌
"""
        return out + "".join(texts)

    def rules(self):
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
