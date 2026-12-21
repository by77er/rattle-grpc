#!/usr/bin/env python3
"""Tries the greeter, which has to listen on 127.0.0.1:7010. It needs the package grpcio."""

import grpc


def text(value):
    """A message with one string as its field 1, of up to 127 bytes."""
    data = value.encode()
    return bytes([10, len(data)]) + data if data else b""


def read(data):
    return data[2:].decode()


channel = grpc.insecure_channel("127.0.0.1:7010")
greet = channel.unary_unary("/greeter.Greeter/Greet", text, read)
greet_all = channel.stream_stream("/greeter.Greeter/GreetAll", text, read)
token = [("token", "secret")]

assert greet("Ada", metadata=token) == "Hello, Ada!"
print("ok greet")
names = [f"number {i}" for i in range(1000)]
assert list(greet_all(iter(names), metadata=token)) == [f"Hello, {name}!" for name in names]
print("ok greet_all")
answers = [greet.future(name, metadata=token) for name in names[:90]]
assert [answer.result() for answer in answers] == [f"Hello, {name}!" for name in names[:90]]
print("ok many at once")
for metadata in [[], [("token", "guess")]]:
    try:
        greet("Eve", metadata=metadata)
        raise AssertionError("a call without the token was answered")
    except grpc.RpcError as error:
        assert error.code() == grpc.StatusCode.UNAUTHENTICATED and error.details() == "the call isn't allowed"
print("ok without the token")
