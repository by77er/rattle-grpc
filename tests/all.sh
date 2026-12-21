#!/bin/bash
# Checks every proof, and then tries the server with what can be found of these:
#   GO_CLIENT, GO_SERVER, JAVA_JARS   see tests/interop/run.sh
#   WHEELS                 a folder with the wheels of h2, hpack and hyperframe from PyPI
# tests/mutations.py is apart, since it takes several minutes. The Protobuf crates have tests/protobuf/run.sh.
set -e
cd "$(dirname "$0")/.."
tests/dependencies.sh
nice bazel build //core:grpc_core //server:rattle_grpc //tests/interop:interop //tests/interop/client:client
bazel-bin/tests/interop/interop & server=$!
trap 'kill $server' EXIT
sleep 0.5
tests/interop/run.sh
if [ -n "$WHEELS" ]; then
    export PYTHONPATH=$(ls "$WHEELS"/*.whl | paste -sd:)
    tests/interop/fuzz.py 7009 40 $server
    tests/interop/fuzz_client.py bazel-bin/tests/interop/client/client 40
fi
