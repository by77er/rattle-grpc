# rattle-grpc

Protocol Buffers and a gRPC server for [Rattle](https://github.com/anthropics/rattle), with proofs.

- `protobuf` reads and writes proto3's wire format, and `codegen` has the Bazel rule `rattle_proto_library`, which makes a crate
  of `.proto` files.
- `server` runs gRPC calls of all four kinds, with metadata, deadlines and cancellation. A service can have layers around it.

[`examples/greeter`](examples/greeter/src/main.rt) is a whole server with two layers. [VERIFICATION.md](VERIFICATION.md) lists what is
proved, what is only tested, and what isn't here. `tests/all.sh` checks the proofs and runs gRPC's interoperability tests.
