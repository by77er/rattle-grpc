# Protocol Buffers for Rattle

The binary format of proto3, and a generator that makes Rattle types and service traits from `.proto` files. No input or
output: bytes go in, messages come out. What is proved, and what is only tested, is in [VERIFICATION.md](VERIFICATION.md).

## Use

```python
load("//codegen:defs.bzl", "rattle_proto_library")

rattle_proto_library(
    name = "demo",            # The crate's name.
    srcs = ["demo.proto"],
    deps = [],                # The rattle_proto_library of each file that they import and that isn't in `srcs`.
)
```

Give each such library a package of its own. The types of `google/protobuf/*.proto` are in `//protobuf/well_known`.

```rust
use demo::Point;
use protobuf::message::{decode, decode_within, encode, Message};

let mut point = Point::new();
point.x = 3;
let bytes = encode(&point);
let point: Point = decode(&bytes)?;                    // Up to 2^31 - 1 bytes and 100 levels.
let point: Point = decode_within(&bytes, 4096, 10)?;   // Limits of your own.
```

| In the `.proto` file | In Rattle |
| --- | --- |
| a message | a struct with public fields, and `unknown_fields` |
| a number, `bool`, `string`, `bytes` | the number, `bool`, `String`, `Vec<u8>` |
| `optional`, or a field that is a message | an `Option`, in a `Box` if the message holds itself |
| `repeated` | a `Vec` |
| a map | a `Vec` of pairs. `pair::get` finds a key's value. |
| an enum | `i32` in a field, since any number may come, and an enum with `from_number` and `number` |
| a `oneof` | an `Option` of an enum |

proto2, editions, JSON and the text format are out of scope.

## Services

`service Drawing` becomes a trait with a method for each call:

```rust
pub trait Drawing<C, E> {
    // rpc Draw(Shape) returns (Point);
    fn draw(&self, call: &C, request: Shape) -> impl Future<Output = Result<Point, E>> + Drop + Send;
    // rpc Watch(Shape) returns (stream Point);
    fn watch<'a>(&self, call: &'a C, request: Shape, replies: Replies<'a, C, Point>)
        -> impl Future<Output = Result<(), E>> + Drop + Send where C: 'a;
    // rpc Send(stream Point) returns (Shape);
    fn send<'a>(&self, call: &'a C, requests: Requests<'a, C, Point>)
        -> impl Future<Output = Result<Shape, E>> + Drop + Send where C: 'a;
    // rpc Talk(stream Point) returns (stream Shape);
    fn talk<'a>(&self, call: &'a C, requests: Requests<'a, C, Point>, replies: Replies<'a, C, Shape>)
        -> impl Future<Output = Result<(), E>> + Drop + Send where C: 'a;
}
```

An impl may write `async fn`. `C` is a `service::Call`: what carries one call's messages as bytes. `E` is how a call fails, and
is `From<service::Closed>`. A server hands a call to the right method with

```rust
pub async fn serve_drawing<S, C, E>(service: &S, path: &str, call: &C) -> Option<Result<(), E>>
```

which gives `None`, and leaves the call alone, if the service has no such path. `DrawingCall::of(path)` finds that out ahead.
[An example](../tests/protobuf/service/src/main.rt) has an impl with all four kinds.

## The generator

`codegen/` is a plugin of the standard `protoc`, which Bazel gets from the Protobuf project's releases, pinned by its SHA-256.
It is written in Python, with nothing but its standard library: it is short, it needs no crate that it would make itself, and
its output is proved. Besides the types, it writes what they mean (`specs/`) and proofs (`proofs/`).

A message with more than 40 fields is written and read in parts of about ten fields, as one function's proof would be too large.
A message that holds itself, as a tree does, isn't proved to end.

## Check it

```sh
bazel build //protobuf/... //codegen/... //tests/protobuf/...   # The proofs.
bazel test //tests/protobuf/...                                 # The tests, with the official conformance suite.
tests/protobuf/mutations.py                                     # Broken versions, which the proofs have to refuse.
```
