#!/bin/bash
# Runs gRPC's interoperability tests against tests/interop, which has to listen on 127.0.0.1:7009.
#   GO_CLIENT   the program of `go install google.golang.org/grpc/interop/client@latest`
#   GO_SERVER   the program of `go install google.golang.org/grpc/interop/server@latest`, for this library's client
#   JAVA_JARS   a folder with io.grpc:grpc-interop-testing and all that it depends on, from Maven Central
# The cases that aren't here need TLS or a Google account, or compression, which this server doesn't have.
CASES="empty_unary large_unary client_streaming server_streaming ping_pong empty_stream timeout_on_sleeping_server
cancel_after_begin cancel_after_first_response status_code_and_message special_status_message custom_metadata
unimplemented_method unimplemented_service"
bad=0
OURS=bazel-bin/tests/interop/client/client
try() {
    local name=$1; shift
    if output=$(timeout 60 "$@" 2>&1); then echo "ok     $name"; else bad=1; echo "FAILED $name"; echo "$output" | tail -${LINES_SHOWN:-12}; fi
}
if [ -n "$GO_SERVER" ]; then
    "$GO_SERVER" --port=7011 & other=$!
    trap 'kill $other' EXIT
    sleep 1
fi
for case in $CASES; do
    [ -x "$OURS" ] && try "ours $case" "$OURS" 7009 "$case"
    [ -n "$GO_SERVER" ] && try "ours, with Go's server, $case" "$OURS" 7011 "$case"
    [ -n "$GO_CLIENT" ] && try "go $case" "$GO_CLIENT" --server_host=127.0.0.1 --server_port=7009 --test_case="$case"
    [ -n "$JAVA_JARS" ] && try "java $case" java -Xmx200m -cp "$JAVA_JARS/*" io.grpc.testing.integration.TestServiceClient \
        --server_host=127.0.0.1 --server_port=7009 --use_tls=false --test_case="$case"
done
exit $bad
