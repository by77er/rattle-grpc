"""Runs the official conformance suite, and checks that it skips only what this library doesn't do.

That is JSON, the text format, and proto2 and editions, whose test messages have groups and extensions.
"""

import collections
import re
import subprocess
import sys
import tempfile


def reason(line):
    """Why a skipped test may be skipped, or None if it may not."""
    request = line.split(", response=")[0]
    if "requested_output_format: JSON" in request or " json_payload: " in request:
        return "JSON"
    if "requested_output_format: TEXT_FORMAT" in request or " text_payload: " in request:
        return "text format"
    kind = re.search(r'message_type: "([^"]*)"', request)
    if kind and not kind[1].startswith("protobuf_test_messages.proto3."):
        return "proto2 and editions"
    return None


def main():
    runner, testee = sys.argv[1:3]
    with tempfile.TemporaryDirectory() as out:
        run = subprocess.run(
            [runner, "--verbose", "--enforce_recommended", "--output_dir", out, testee],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    lines = run.stdout.decode(errors="replace").splitlines()
    skipped = collections.Counter(reason(line) for line in lines if line.startswith("SKIPPED"))
    totals = [line for line in lines if line.startswith("CONFORMANCE SUITE")]
    print("\n".join(totals))
    for why, count in skipped.items():
        print(f"skipped {count}: {why or 'NO GOOD REASON'}")
    passed = re.search(r"PASSED: (\d+) successes, \d+ skipped, 0 expected failures, 0 unexpected", totals[0]) if totals else None
    if run.returncode or not passed or int(passed[1]) < 700 or None in skipped:
        print("\n".join(line[:500] for line in lines if line.startswith("ERROR") or "FAILED" in line))
        sys.exit("the suite failed")


main()
