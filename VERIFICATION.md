# What is proved of gRPC's rules, the server and the client

`bazel build //core:grpc_core //server:rattle_grpc` checks every proof here. [protobuf/VERIFICATION.md](protobuf/VERIFICATION.md) is
about the messages. "Proved" means for whatever bytes a client sends, however they are split, and in whatever order the handler does
things. "Tested" means that `tests/interop` tried it.

The crate `grpc_core` has the rules of the protocol. It does no input or output. The crate `rattle_grpc` applies them to one HTTP/2
stream per call. `grpc_core` also has the rules for a client's side of a call, and `rattle_grpc` runs them on a connection too.

| Property | Status | Where | Relies on |
| --- | --- | --- | --- |
| Reading a body, a deadline, or metadata in base64 ends, never panics and reads nothing out of bounds. | Proved | all of `core` (`#![total] #![never_panics]`) | |
| However a body is split, the messages taken from it are those that the client sent, whole and in order. | Proved | `HoweverSplit`, `TakesAll` in `Reading.antt` | `frame` in `Framing.antt` is gRPC's format |
| A message over the limit, or one with a flag that isn't zero, is refused before its bytes are kept. | Proved | `first_frame`, `Incoming::take` | |
| A response is a head, then bytes, then one end, with nothing after it. The end is a status or a reset. | Proved, for whatever the handler does | `KeepsOrder`, `EndsOnce` in `Replies.antt` | |
| If the status is 0, the client got every reply that the handler sent, whole and in order. | Proved | `FineMeansAll` | |
| Before any status there are only whole replies: the first ones that the handler sent. | Proved | `StatusAfterWhole` | |
| The end that these rules choose is the one that is sent. No pair of a rule and a stream is left over. | Proved | `InStep`, `Fits`, `IsLast` in `Exchanges.antt` | |
| A call ends by its handler's own result, the client's cancellation, or the end of its time, and by nothing else. | Proved | `Reached` in `Futures.antt` | What the end of a sleep means is up to `Clock` |
| When a call ends, its handler is dropped, and all that it holds. | By Rattle's rules for `.await` | `answer.rt`; tried by "late" and "gone" calls | |
| A status message comes back as it was from its escaped form. | Proved | `MessageComesBack` | |
| Bytes come back as they were from base64. | Proved | `BytesComeBack` | |
| A `grpc-timeout` is read as exactly the time that it writes. | Proved | `IsTime` in `Timeouts.antt` | |
| A reply goes to the stream of its own call. | Proved in `rattle-h2`, for each stream. Here a call has the two halves of its own stream and no other. | `Exchange` | |
| The status is the right one for what went wrong. | **Tested** | `tests/interop/fuzz.py`: a wrong call of twelve kinds each has a status that it must get | |
| A client is told messages and then one status at most, with nothing after it, whatever the server does. | Proved | `TellsInOrder` in `Answers.antt` | |
| Once a client's call is over, for whatever reason, asking for what is next gives a status after finitely many messages. | Proved | `TellsTheEnd` | That the call's end is noticed is up to the connection and the clock |
| If a client is told that all went well, the server said so, and the messages are all that came, whole and in order. | Proved | `FineMeansAll` in `Answers.antt` | |
| Wherever a connection breaks off, the messages that one end is told are the first of those that the other end sent. This holds both ways. | Proved, for two ends that both follow these rules | `FirstOfTheSent`, `RequestsArrive` in `BothEnds.antt` | That HTTP/2 carries a body unchanged, which `rattle-h2` proves for its two ends |
| If a client is told that all went well, it was told every message that the server's handler sent. | Proved, likewise | `FineMeansSame` | That a stream's end comes after all of its bytes |
| A deadline is written so that a server reads at least the time that was meant, and less than one unit more. | Proved | `Near` in the contract of `timeout::write`, and `ReadsWhatItSays` in `Timeouts.antt` | |
| A client's call ends with exactly one status, whatever the server sends, and reading what the server sent never panics. | Proved | `Keeps`, `IsTold` in `server/specs/Hearings.antt`; `hearing.rt` is `#[total] #[never_panics]` | |
| The code of that status is the one that the rules above chose for what came, which `Because` explains. | Proved | `TellsCode` in `Hearings.antt` | |
| A call whose connection breaks off ends with `Unavailable`, unless it had already ended. | Proved, from the moment that the break is noticed | the `lost` clause of `Hearing::cut` | That HTTP/2 tells each request when the connection is over, which `tests/both` in `rattle-h2` tries |
| The status is the one that the server's answer means, and a call that the server refused before it did anything with it may be sent again, and only such a call. | **Tested** | `tests/interop/fuzz_client.py`: a server that answers in 14 right and wrong ways and then breaks off or sends junk; each call must get the status that its answer means | |
| It works with others' clients. | **Tested** | all 14 of gRPC's interoperability tests that need no TLS, account or compression, with the clients for Go and Java; and `examples/greeter/try.py` with Python's |
| It works with others' servers. | **Tested** | the same 14 tests with this client, against Go's server and against this server | |

## Limits

| What | Limit |
| --- | --- |
| A message that comes in | `Limits::message`, 4 MiB at first |
| The time of a call | `Limits::time`, an hour at first, or less if the client says so. It also frees a call whose client doesn't read. |
| Replies that wait | One message for each call, and 64 KiB in the connection |
| Requests that wait | One message for each call, and what HTTP/2's window lets in |
| Time between the client's messages | `Limits::between`, none at first. Once a handler has waited that long for the next message, the call ends with `DeadlineExceeded`, between once and twice the time after the last one. Tested: `quiet` in `tests/streams.py`, which fails without it. |
| A server that stops | With `answer_with` and a stop future, such as `rattle_h2::Stop::stopped`, a call under way ends with `Unavailable`, and the connection sends a GOAWAY. Tested: `stopped` in `tests/streams.py` sends the greeter SIGTERM, and checks the status and that it exits by itself. It fails when the stop future is ignored. |

## What isn't proved, and why

- **That a call ends in time.** The proofs say what an end shows, not that one comes. That is up to the clock and the executor.
- **The async functions around the rules** are proved to stay in bounds and to keep `InStep`. That they do the steps in the right order,
  such as sending all replies before a good status, is tested; if they didn't, the rules would choose a reset and not a wrong status.
- **Which status a mistake gets**, and which field names a program may use, are code without a specification.

## Trusted

- Rattle, its checker and its standard library, with what they rest on; and what `rattle-h2` and `rattle-service` list.
- No axioms, no `unsafe`, and no clause that is skipped or only checked when it runs.
- The specifications say what gRPC's documents say. `tests/mutations.py` breaks the code in 58 ways, and a proof refuses each.

## Not here

TLS, compression, reflection and health checks. If the time of a call is over while a reply is sent in part, the stream is
reset, since a status can't come in the middle of a message.
