"""Writes the proofs of a library."""


class Proofs:
    def __init__(self, library):
        self.library = library

    def invariants(self):
        return "-- Made from .proto files by rattle_proto_library. Don't edit it.\n"

    def text(self):
        return """-- Made from .proto files by rattle_proto_library. Don't edit it.
from Rattle.core.specs.Lemmas.Auto use with_elements
from std.List use append-nil, append_assoc

pub ruleset default_tactic = (with_elements, append_assoc, append-nil)
"""
