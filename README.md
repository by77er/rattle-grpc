# rattle-grpc

Protocol Buffers and gRPC for [Rattle](https://github.com/anthropics/rattle), server and client, with proofs.

- `protobuf` reads and writes proto3's wire format, and `codegen` has the Bazel rule `rattle_proto_library`, which makes a crate
  of `.proto` files: messages, a trait for each service, and a client for it.
- `server` runs gRPC calls of all four kinds on [rattle-h2](https://github.com/by77er/rattle-h2), as a server and as a client,
  with metadata, deadlines, cancellation and status. A service can have the layers of
  [rattle-service](https://github.com/by77er/rattle-service) around it, and so can a client.

[VERIFICATION.md](VERIFICATION.md) lists what is proved, what is only tested, and what isn't here. Among what is proved: whatever a
client sends, the server's response is a head, whole messages and one end; whatever a server sends, a client's call ends with
exactly one status, the one that gRPC's rules give for what came, and reading it never panics.

**This is a research project.** It is unofficial, and not affiliated with or endorsed by Anthropic. It is built on Rattle, a
research preview with known holes, and isn't meant for production.

**Documentation:** [`rattle_grpc`](https://by77er.github.io/rattle-doc/rattle_grpc/0.1.0/rattle_grpc/) · [`grpc_core`](https://by77er.github.io/rattle-doc/rattle_grpc/0.1.0/grpc_core/) · [`protobuf`](https://by77er.github.io/rattle-doc/rattle_grpc/0.1.0/protobuf/), made by [rattle-doc](https://github.com/by77er/rattle-doc): each item's contract and whether it is proved.

## An example

From `greeter.proto`:

```proto
service Greeter {
  rpc Greet (Name) returns (Greeting);
  rpc GreetAll (stream Name) returns (stream Greeting);
}
```

`rattle_proto_library` makes the trait `Greeter`, which a server implements:

```rust
impl Greeter<Call, Status> for Greets {
    async fn greet(&self, _call: &Call, name: Name) -> Result<Greeting, Status> {
        Ok(greeting(&name))
    }

    async fn greet_all<'a>(
        &self,
        _call: &'a Call,
        mut names: Requests<'a, Call, Name>,
        mut greetings: Replies<'a, Call, Greeting>,
    ) -> Result<(), Status> {
        while let Some(name) = names.next().await? {
            greetings.send(&greeting(&name)).await?;
        }
        Ok(())
    }
}
```

and the client `GreeterClient`, whose methods give the reply or the call's `Status`:

```rust
let greeter = GreeterClient { caller: Client::new(channel).with_time(Duration::from_secs(5)) };
let greeting = greeter.greet(&name).await?;
```

[`examples/greeter`](examples/greeter/src/main.rt) is a whole server, with an authorization layer and a limit on calls at once,
on [rattle-async](https://github.com/by77er/rattle-async). It ends a stream of requests that goes quiet (`Limits::between`),
and stops in good order on SIGTERM: `answer_with` ends the calls under way with `Unavailable` when `Stop::stopped` does. `tests/interop/client` is a whole client.

## Build and test

You need Linux on x86-64 with AVX2, Bazel, and a built checkout of Rattle at commit
[`3237c1496`](https://github.com/anthropics/rattle/commit/3237c1496bb7566637d2bacf51c67d8c984d4e56), built as its README says, at
`../ext/rattle/rattle` beside this repository, or named with `--override_module=rattle=/path/to/rattle/rattle`.

```sh
bazel build //core:grpc_core //server:rattle_grpc   # checks every proof
tests/all.sh                                       # the proofs, gRPC's interoperability tests, and fuzzers
python3 tests/mutations.py                         # breaks the code in 58 ways, and checks that a proof refuses each
tests/protobuf/run.sh                              # the Protobuf crates against protoc's conformance tests
```

`tests/all.sh` uses what it finds of these: `GO_CLIENT` and `GO_SERVER`, the interop programs of grpc-go; `JAVA_JARS`, grpc-java's
interop tests and what they need, from Maven Central; `WHEELS`, the wheels of `h2`, `hpack` and `hyperframe` from PyPI.
`tests/interop/run.sh` says more. The servers listen on 127.0.0.1 only.

## Versioning

Releases follow [semantic versioning](https://semver.org): the version is in `MODULE.bazel`, and each release has a tag
`vX.Y.Z` and a GitHub release. While the version is 0.x, a minor release (0.1 → 0.2) may break what uses it, and a patch
release (0.1.0 → 0.1.1) only fixes. The public API is the public items of `@rattle_grpc//core:grpc_core`,
`@rattle_grpc//server:rattle_grpc`, `@rattle_grpc//protobuf` and `@rattle_grpc//protobuf/well_known`, the contracts on
those items, and the labels of those targets. A contract that asks more of its caller, or promises less, is a breaking
change. Examples, tests and tools may change in any release. The macro `rattle_proto_library` in
`@rattle_grpc//codegen:defs.bzl`, and the code that it generates, are part of it too.

The `rat.toml` files are for [rat](https://github.com/querygraph/rat), a package manager for Rattle. A release changes the
version there too.

## Credits and licence

Apache-2.0, as Rattle. The `.proto` files in `tests/interop/proto/grpc/testing` are gRPC's, from
[grpc/grpc](https://github.com/grpc/grpc), under Apache-2.0, with their headers.
