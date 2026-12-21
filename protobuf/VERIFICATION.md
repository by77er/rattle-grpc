# What is proved

`bazel build //protobuf/... //tests/protobuf/...` checks every proof here. "Proved" means for whatever bytes come in, and for
whatever messages a program makes. "Tested" means that `bazel test //tests/protobuf/...` tried it.

What the bytes mean is written down in `specs/`, apart from the code. For each `.proto` file the generator writes a `specs/`
too: for a message `M`, `M-empty` is a message with nothing set, `M-wire` its bytes, and `M-step` what one more field makes of it.
Then it writes the code, and proofs that the code does that. In the table, "every message" means each one of a crate that
`rattle_proto_library` makes, since such a crate builds only if its proofs hold.

| Property | Status | Where | Relies on |
| --- | --- | --- | --- |
| No input makes decoding panic, overflow a number or read out of bounds. | Proved, for the runtime and every message | `#![never_panics]` | That there is memory for the message |
| Decoding ends. | Proved for the runtime by itself and for messages that don't hold themselves | `#![total]` | See below for the others |
| Decoding refuses more bytes than the limit, and more levels of messages and groups than the limit. | Proved | `decoded` in `specs/Messages.antt`, the `ensures` of `decode` and `decode_within` | |
| `decode` gives exactly the message that the specification gives for the bytes, or an error exactly if that has none. | Proved for every message, but not which error it is | `decode`, `merge`, `merge_field` | That `specs/` says what the Protobuf documentation says |
| `encode` gives exactly the bytes that the specification has, and `encoded_len` is their number. | Proved for every message | `encode`, `put`, `encoded_len` | |
| **Any message that is encoded and then decoded is the same message.** | Proved for every message, also with maps, oneofs, floats, messages inside themselves and unknown fields | `M-again` in the generated `specs/Rounds.antt`, with the two rows above | `M-Fits`, see below |
| Varints, tags, fixed words, zigzag, and each type of number come back as they were, whatever bytes follow. | Proved | `lemmas/Again.antt`, `Values.antt`, `Words.antt` | |
| A varint has at most 10 bytes, and a tag at most 5, with a number from 1 to 2^29 - 1. | Proved | `specs/Varints.antt`, `specs/Fields.antt` | |
| Strings that aren't UTF-8 are refused. | Proved | `to_string` in `specs/Scalars.antt` | The standard library's proof of its UTF-8 check |
| Numbers are read both packed and one by one, whichever way the field is declared. | Proved | `read_packed` in `specs/Shapes.antt` | |
| A field that the message doesn't know, or that has another wire type, is kept byte for byte, in order, and written again. | Proved | the last line of each `M-step`; `field-whole` in `lemmas/Ends.antt`; `keeps_strange` in `lemmas/Rounds.antt` | |
| Groups are skipped as a whole, with the right end, and kept as unknown fields. | Proved | `group_after` in `specs/Fields.antt` | |
| `pair::get` gives the value of the last pair with the key. | Proved | `last_value` in `specs/Pairs.antt` | |
| A path leads to its own call, and to none exactly if the service has none for it. | Proved for every service | `Drawing-Is` and `Drawing-Answers` in the generated `specs/Lib.antt` | |
| For a path that isn't the service's, no method is called and the call isn't used. | **Tested.** By types it can't be otherwise: a method needs a `DrawingCall`, which such a path doesn't give. | `tests/protobuf/service` | |
| A method of each kind gets its requests and sends its replies, and a wrong number of requests is refused. | **Tested** | `tests/protobuf/service` | |
| It works as others' implementations do. | **Tested** | see "Tests" | |

## What a message has to fit in

`M-Fits` is what the theorem asks of a message before it promises that it comes back:

- The numbers are in the range of their types and strings are UTF-8, as they always are in a program.
- Each part has fewer than 2^64 bytes.
- Messages in it don't nest deeper than the limit that `decode` is given.
- `unknown_fields` has whole fields that the message doesn't know. After `decode` it does. A program that writes there itself
  can break this, and then `decode` may read those bytes as something else.

## What isn't proved, and why

- **That decoding ends for messages that hold themselves,** such as a tree. Rattle can't yet prove that of a type that goes through
  the runtime's generic code to itself. They are proved to give the right result if they end, and `decode` goes down only as many
  levels as its limit. The fuzzer has such messages.
- **Which error comes.** The proofs say when there is one.
- **The async code** (`Requests`, `Replies`, `only_request`, `run_…`) is proved not to panic by itself, and its order of calls is
  tested. Contracts on async functions would have to speak of what the other side sends, and a `Call` promises nothing of that.
- **That the generator reads a `.proto` file rightly.** Its specifications and its code are proved to agree, but both come from it.
  If it took a field's number wrongly in both, the proofs would hold. Conformance and the comparison with `protoc` test this.
- **Time and memory.** A decoded message can be larger in memory than its bytes, so limit those.

## Tests

- **The official conformance suite** of Protobuf 36.2, binary proto3: 707 tests pass and none fails, with the recommended ones
  enforced. It skips 2110 more in the same run, 1403 for JSON and 707 for proto2 and the editions, and all 445 of the text
  format, as these are out of scope.
- **Against `protoc`.** `against_protoc` makes random messages and broken ones, and compares what we read and write with
  `protoc --encode` and `--decode`. Of 60,000, none differed but for one kind that is meant: a tag of five bytes with
  more than 32 bits, which `protoc` cuts off and we refuse.
- **A service** with a call of each kind, over a call that is only queues.

`tests/protobuf/mutations.py` breaks the runtime and the generated code in 31 ways, and checks that a proof refuses each.

## Trusted

- Rattle, its checker and its standard library, with what they rest on.
- The specifications in `specs/`, and that the generator writes them as the `.proto` file means.
- `protoc`, which reads the `.proto` file.
- No axioms, no `unsafe`, and no clause that is skipped or only checked when it runs.
