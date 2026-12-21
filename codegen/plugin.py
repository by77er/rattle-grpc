"""A plugin for protoc, which makes the crate of a rattle_proto_library. Its parameters are

- `crate=NAME`, the crate that it makes, and
- `from=FILE:CRATE`, once for each .proto file that another crate has the types of.
"""

import sys

import descriptor
from antt import Specs
from proofs import Proofs
from model import Library, Unsupported
from rattle import Code
from rounds import Rounds


def files(request):
    crate, crates = None, {}
    for part in request.parameter.split(","):
        key, _, value = part.partition("=")
        if key == "crate":
            crate = value
        elif key == "from":
            file, _, its = value.rpartition(":")
            crates[file] = its
        elif part:
            raise Unsupported(f"there is no parameter {key}")
    if not crate:
        raise Unsupported("the parameter crate=NAME is missing")
    library = Library(request, crate, crates)
    return {
        "src/lib.rt": Code(library).text(),
        "specs/Lib.antt": Specs(library).text(),
        "specs/Rounds.antt": Rounds(library).text(),
        "proofs/Lib.antt": Proofs(library).text(),
        "proofs/Rules.antt": Proofs(library).rules(),
        "proofs/Large.antt": Proofs(library).large(),
        "proofs/Invariants.antt": Proofs(library).invariants(),
    }


def main():
    request = descriptor.Request(sys.stdin.buffer.read())
    try:
        out = descriptor.response(files(request))
    except Unsupported as error:
        out = descriptor.response({}, str(error))
    sys.stdout.buffer.write(out)


if __name__ == "__main__":
    main()
