#!/usr/bin/env python3
"""Breaks the runtime and the generator in many ways, and checks that a proof refuses each one.

Run it from the repository's root:  tests/protobuf/mutations.py [word]
With a word, it runs only the mutations whose names have it. It changes only a copy of the sources.
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

VARINT, WORD, FIELD, ZIGZAG = (f"protobuf/src/{name}.rt" for name in ("varint", "word", "field", "zigzag"))
MESSAGE, SHAPE, SCALAR, PAIR = (f"protobuf/src/{name}.rt" for name in ("message", "shape", "scalar", "pair"))
RUNTIME, DEMO, RING = "//protobuf:protobuf", "//tests/protobuf/demo:demo", "//tests/protobuf/ring:ring"
DEMO_CODE, RING_CODE = "tests/protobuf/demo/src/lib.rt", "tests/protobuf/ring/src/lib.rt"

# What it breaks, the crate, the file, the text to replace, and the new text.
MUTATIONS = [
    ("a varint has the wrong base", RUNTIME, VARINT, "more * 128", "more * 64"),
    ("a varint has nine bytes at most", RUNTIME, VARINT, "pub const MOST_BYTES: u32 = 10;", "pub const MOST_BYTES: u32 = 9;"),
    ("the tenth byte keeps all its bits", RUNTIME, VARINT, "if left == 1 { bytes[0] as u64 % 2 }", "if left == 0 { bytes[0] as u64 % 2 }"),
    ("a varint's last byte says that more follow", RUNTIME, VARINT, "out.push(value as u8);", "out.push(value as u8 + 128);"),
    ("a varint's size is off at 128", RUNTIME, VARINT, "if value < 128 { 1 } else", "if value <= 128 { 1 } else"),
    ("a word is read from the wrong end", RUNTIME, WORD, "bytes[2] as u32 * 65_536 + bytes[3] as u32 * 16_777_216",
     "bytes[3] as u32 * 65_536 + bytes[2] as u32 * 16_777_216"),
    ("a word may be cut past the end", RUNTIME, FIELD, "word::read32(bytes)), &bytes[4..]", "word::read32(bytes)), &bytes[5..]"),
    ("zigzag is off by one for negative numbers", RUNTIME, ZIGZAG, "-half - 1", "-half"),
    ("field number 0 is taken", RUNTIME, FIELD, "tag < 8 ||", "tag < 1 ||"),
    ("a tag may have ten bytes", RUNTIME, FIELD, "rest.len() + 5 < bytes.len()", "rest.len() + 10 < bytes.len()"),
    ("a length may go past the end", RUNTIME, FIELD, "size > rest.len() as u64", "size > rest.len() as u64 + 1"),
    ("a group may end with another's number", RUNTIME, FIELD, "if tag.number == number {", "if tag.number == tag.number {"),
    ("groups may nest without a limit", RUNTIME, FIELD, "skip_group(tag.number, depth - 1, rest)?;\n        return",
     "skip_group(tag.number, depth, rest)?;\n        return"),
    ("the raw bytes miss the end of the field", RUNTIME, FIELD, "Ok((Field { number: tag.number, value, raw: &bytes[..bytes.len() - after.len()] }, after))",
     "Ok((Field { number: tag.number, value, raw: &bytes[..bytes.len() - rest.len()] }, after))"),
    ("a message that is too long is read", RUNTIME, MESSAGE, "if bytes.len() > most_bytes {", "if bytes.len() / 2 > most_bytes {"),
    ("messages may nest one level too deep", RUNTIME, MESSAGE, "merge(slot, *bytes, depth - 1)?;", "merge(slot, *bytes, depth)?;"),
    ("the default limit is another", RUNTIME, MESSAGE, "pub const MOST_LEVELS: u32 = 100;", "pub const MOST_LEVELS: u32 = 101;"),
    ("a message is written without its size", RUNTIME, MESSAGE, "        varint::put(out, item.encoded_len());\n", ""),
    ("a field with its default is written", RUNTIME, SHAPE, "if !C::is_blank(item) {", "if true {"),
    ("a list keeps only its last item", RUNTIME, SHAPE, "    if found {\n        slot.push(item);", "    if found {\n        slot.clear();\n        slot.push(item);"),
    ("a repeated message isn't merged with the first", RUNTIME, SHAPE, "Some(item) => C::read(item, value, depth),",
     "Some(item) => {\n            *item = C::blank();\n            C::read(item, value, depth)\n        }"),
    ("an int32 is read from too few bits", RUNTIME, SCALAR, "*slot = ((*number % 4_294_967_296) as u32).cast_signed();",
     "*slot = ((*number % 2_147_483_648) as u32).cast_signed();"),
    ("a map's key and value change places", RUNTIME, PAIR, "put_one::<A, K>(1, &item.0, out);\n        put_one::<B, V>(2, &item.1, out);",
     "put_one::<A, K>(2, &item.0, out);\n        put_one::<B, V>(1, &item.1, out);"),
    ("generated: a field has another number", DEMO, DEMO_CODE, "shape::put_single::<i64, scalar::SInt64>(2,", "shape::put_single::<i64, scalar::SInt64>(3,"),
    ("generated: a field has another type", DEMO, DEMO_CODE, "2 => scalar::SInt64::read(", "2 => scalar::Int64::read("),
    ("generated: a field isn't counted in the size", DEMO, DEMO_CODE,
     "        let size = size.saturating_add(shape::size_single::<i32, scalar::Int32>(1, &self.x));\n", ""),
    ("generated: unknown fields are dropped", DEMO, DEMO_CODE, "shape::put_unknown(field.raw, &mut self.unknown_fields);", ""),
    ("generated: unknown fields aren't written", DEMO, DEMO_CODE, "        shape::put_unknown(&self.unknown_fields, out);\n", ""),
    ("generated: a path leads to another call", DEMO, DEMO_CODE, '"/demo.v1.Drawing/Draw" => Some(DrawingCall::Draw)',
     '"/demo.v1.Drawing/Draw" => Some(DrawingCall::Watch)'),
    ("generated: any path is served", DEMO, DEMO_CODE, "            _ => None,\n        }\n    }\n\n    #[total]\n    pub fn path",
     "            _ => Some(DrawingCall::Draw),\n        }\n    }\n\n    #[total]\n    pub fn path"),
    ("generated: a message inside itself has another number", RING, RING_CODE,
     "shape::put_maybe::<boxed::Box<Tree>, message::Boxed>(2,", "shape::put_maybe::<boxed::Box<Tree>, message::Boxed>(3,"),
]


def refusal(root, work, mutation):
    """The first error that the broken code gives, or none if it passes."""
    _, crate, file, old, new = mutation
    package, _, name = crate.removeprefix("//").partition(":")
    trial = f"{name}.dev"
    runfiles = root / "bazel-bin" / package / f"{trial}.runfiles"
    copy = pathlib.Path(tempfile.mkdtemp(dir=work))
    shutil.copytree(runfiles / "_main", copy / "_main")
    for entry in runfiles.iterdir():
        if entry.name not in ("_main", "MANIFEST"):
            (copy / entry.name).symlink_to(entry)
    path = copy / "_main" / file
    source = path.read_text()
    if old not in source:
        return "BAD MUTATION: its text isn't there"
    path.chmod(0o644)
    path.write_text(source.replace(old, new, 1))
    run = subprocess.run(
        ["nice", "-n", "15", f"{package}/{trial}"], cwd=copy / "_main", text=True, capture_output=True,
        env={**os.environ, "RATTLE_DEV_STATE": str(copy / "state")}, check=False)
    output = run.stdout + run.stderr
    shutil.rmtree(copy, ignore_errors=True)
    if run.returncode == 0:
        return None
    if len(sys.argv) > 1:
        print(output)
    errors = [line for line in output.splitlines() if line.startswith("error")]
    if errors and "has no `" in errors[0]:
        return "BAD MUTATION: a proof names something that is gone, " + errors[0]
    return errors[0] if errors else "BAD MUTATION: " + output[:300]


def main():
    root = pathlib.Path(__file__).resolve().parent.parent.parent
    word = sys.argv[1] if len(sys.argv) > 1 else ""
    chosen = [mutation for mutation in MUTATIONS if word in mutation[0]]
    for crate in sorted({mutation[1] for mutation in chosen}):
        subprocess.run(["bazel", "run", "--ui_event_filters=-info", "--noshow_progress", f"{crate}.dev"],
                       cwd=root, check=True, stdout=subprocess.DEVNULL)
    missed = 0
    with tempfile.TemporaryDirectory() as work:
        for mutation in chosen:
            error = refusal(root, work, mutation)
            if error is None or error.startswith("BAD"):
                missed += 1
                print(f"MISSED   {mutation[0]}: {error or 'the broken code passes'}", flush=True)
            else:
                print(f"refused  {mutation[0]}\n           {error[:150]}", flush=True)
    print(f"{len(chosen) - missed} of {len(chosen)} broken versions were refused")
    sys.exit(missed != 0)


main()
