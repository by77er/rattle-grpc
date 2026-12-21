#!/usr/bin/env python3
"""Breaks the code of core/ and server/ in many ways, and checks that a proof refuses each one.

Run it from the repository's root:  tests/mutations.py [word]
With a word, it runs only the mutations whose names have it. It changes only a copy of the sources. JOBS says how many run
at once.
"""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

INCOMING, OUTGOING, STATUS = "core/src/incoming.rt", "core/src/outgoing.rt", "core/src/status.rt"
TIMEOUT, BASE64 = "core/src/timeout.rt", "core/src/base64.rt"
ANSWER = "core/src/answer.rt"
EXCHANGE, UNTIL = "server/src/exchange.rt", "server/src/until.rt"
HEARING = "server/src/client/hearing.rt"

# What it breaks, the file, the text to replace, and the new text.
MUTATIONS = [
    ("a message may be too long", INCOMING, "if size > most {", "if size > most && size > 0xffff_0000 {"),
    ("a message is taken before it is whole", INCOMING, "        if bytes.len() < end {\n            return Next::More;\n        }\n", ""),
    ("a compressed message is taken as it is", INCOMING, "if bytes[0] != 0 {", "if bytes[0] > 1 {"),
    ("a message is taken twice", INCOMING, "        self.used += end;\n", ""),
    ("a message has its prefix too", INCOMING, "bytes[PREFIX..end].to_vec()", "bytes[..end].to_vec()"),
    ("the length is read in the wrong order", INCOMING, "u32::from_be_bytes", "u32::from_le_bytes"),
    ("bytes that came before are lost", INCOMING, "self.kept = self.kept[self.used..].to_vec();", "self.kept = Vec::new();"),
    ("the head can be sent twice", OUTGOING, "            self.phase = Phase::Open;\n", ""),
    ("a message pushes out the one before", OUTGOING, "self.phase == Phase::Over || self.sent < self.bytes.len() ||", "self.phase == Phase::Over ||"),
    ("messages go on after the status", OUTGOING, "self.phase == Phase::Over || self.sent < self.bytes.len() ||", "self.sent < self.bytes.len() ||"),
    ("the length of a reply is wrong", OUTGOING, "bytes.push(size[3]);", "bytes.push(size[2]);"),
    ("bytes are sent twice", OUTGOING, "self.sent += count;", "self.sent += count / 2;"),
    ("all is well though a reply was lost", OUTGOING, "            _ if is_fine && !all => End::Cut,\n", ""),
    ("a status comes in the middle of a message", OUTGOING, "if all || self.sent == 0 => End::After", "if true => End::After"),
    ("a call can end twice", OUTGOING, "        self.phase = Phase::Over;\n        self.bytes = Vec::new();", "        self.phase = if is_fine { Phase::Over } else { self.phase };\n        self.bytes = Vec::new();"),
    ("two codes have one number", STATUS, "Code::DataLoss => 15", "Code::DataLoss => 14"),
    ("a number stands for another code", STATUS, "5 => Code::NotFound", "5 => Code::AlreadyExists"),
    ("a percent sign isn't escaped", STATUS, " && byte != b'%'", ""),
    ("a control character isn't escaped", STATUS, "byte >= b' '", "byte >= b'\\n'"),
    ("the digits of an escape are swapped", STATUS, "            out.push(hex(byte / 16));\n            out.push(hex(byte % 16));", "            out.push(hex(byte % 16));\n            out.push(hex(byte / 16));"),
    ("minutes are seconds", TIMEOUT, "value as u64 * 60,", "value as u64,"),
    ("a deadline has nine digits", TIMEOUT, "text.len() > 8", "text.len() > 9"),
    ("thousandths lose their rest", TIMEOUT, "value % 1000 * 1_000_000", "0"),
    ("a wrong symbol is read as zero", BASE64, "a >= 64 || b >= 64 || c >= 64 || d >= 64", "a >= 64 || b >= 64 || c >= 64"),
    ("the last byte is lost", BASE64, "        out.push(c % 4 * 64 + d);\n", ""),
    ("the end of a text is lost", BASE64, "        out.push(put_symbol(left[1] % 16 * 4));\n", ""),
    ("a reply goes out before the head", EXCHANGE, "            self.outgoing.open();\n", ""),
    ("a cut call looks as if it had ended well", EXCHANGE, "(End::Cut, Writer::Body(body)) => Last::Reset(body)", "(End::Cut, Writer::Body(body)) => Last::Trailers(body)"),
    ("a chosen end isn't sent", EXCHANGE, "        (End::After, Writer::Body(body)) => Last::Trailers(body),", "        (End::After, writer) => Last::Nothing(writer),"),
    ("more is counted as sent than there is", "server/src/outflow.rt", "count.min(length)", "count"),
    ("a call is late though its clock runs", UNTIL, "                    Poll::Pending => Poll::Pending,", "                    Poll::Pending => Poll::Ready(Ended::Late),"),
    ("a call is late though the client gave it up", UNTIL, "Poll::Ready(()) => Poll::Ready(Ended::Canceled)", "Poll::Ready(()) => Poll::Ready(Ended::Late)"),
    # What a client is told
    ("a server's status may make the client panic", HEARING, 'let code = Code::read(find(fields, b"grpc-status")?);', 'let code = Code::read(find(fields, b"grpc-status").unwrap());'),
    ("a status from the server is taken for another code", HEARING, "Some(given) if given.code == code => given,", "Some(given) => given,"),
    ("a call that went well is told a second status", HEARING, "            Told::Nothing => Said::Over,", "            Told::Nothing => {\n                self.ended = Some(Status::new(Code::Unknown, \"\"));\n                Said::Over\n            }"),
    ("a lost connection looks like a call that went well", HEARING, "if is_lost { Code::Unavailable } else", "if is_lost { Code::Fine } else"),
    ("a response without a status went well", ANSWER, "None => Code::Unknown,\n        });", "None => Code::Fine,\n        });"),
    ("a head without a status went well", ANSWER, "None => Phase::Closed(of_http(http_status)),", "None => Phase::Closed(Code::Fine),"),
    ("another kind of response is read as gRPC's", ANSWER, "http_status == 200 && is_grpc", "http_status == 200"),
    ("an error page is read as gRPC's", ANSWER, "http_status == 200 && is_grpc", "is_grpc"),
    ("a second end counts", ANSWER, "    pub fn close(&mut self, code: Code)\n        ensures { Closes code self.old self.new }\n    {\n        if self.phase == Phase::Waiting || self.phase == Phase::Open {".replace("Open", "Running"), "    pub fn close(&mut self, code: Code)\n        ensures { Closes code self.old self.new }\n    {\n        if self.phase != Phase::Known {"),
    ("a lost connection leaves the call open", ANSWER, "            self.phase = Phase::Closed(code);\n        }\n    }\n\n    /// The client stops", "            self.phase = if code == Code::Unavailable { Phase::Running } else { Phase::Closed(code) };\n        }\n    }\n\n    /// The client stops"),
    ("bytes count after the end", ANSWER, "if self.phase != Phase::Running {", "if self.phase == Phase::Waiting {"),
    ("bytes count before the head", ANSWER, "if self.phase != Phase::Running {", "if self.phase == Phase::Known {"),
    ("the status is told twice", ANSWER, "        self.phase = Phase::Known;\n", ""),
    ("a message that was cut off went well", ANSWER, "                Phase::Closed(Code::Fine) if !self.incoming.is_empty() => Code::Internal,\n", ""),
    ("the status is told before the messages", ANSWER, "        let code = match self.incoming.take(most) {", "        if let Phase::Closed(code) = self.phase {\n            self.phase = Phase::Known;\n            return Told::Status(code);\n        }\n        let code = match self.incoming.take(most) {"),
    ("a call that is over keeps the program waiting", ANSWER, "                Phase::Closed(code) => code,\n", "                Phase::Closed(code) if code != Code::Unavailable => code,\n"),
    ("a call that was stopped goes on", ANSWER, "            self.incoming = Incoming::new();\n        }", "        }"),
    ("a refused stream was cancelled", ANSWER, "        7 => Code::Unavailable,\n", "        7 => Code::Cancelled,\n"),
    ("a status that isn't a number went well", STATUS, "            None => Code::Unknown,\n        }", "            None => Code::Fine,\n        }"),
    ("an unknown status went well", STATUS, "            _ => Code::Unknown,", "            _ => Code::Fine,"),
    ("a percent sign eats what follows", STATUS, "        if high < 16 && low < 16 {", "        if high < 16 || low < 16 {"),
    ("only capital digits are read", STATUS, "        b'a'..=b'f' => digit - b'a' + 10,\n", ""),
    ("a deadline is rounded down", TIMEOUT, "(rest + 999) / 1000", "rest / 1000"),
    ("a deadline has nine digits", TIMEOUT, "if seconds < 99_999 {", "if seconds < 100_001 {"),
    ("a whole hour gets one more", TIMEOUT, "{ 3600 } else { 3599 }", "{ 3600 } else { 3600 }"),
    ("a deadline has zeros left out at its end", TIMEOUT, "text[zeros..].to_vec()", "text[..8 - zeros].to_vec()"),
]

CRATES = {"core": "grpc_core", "server": "rattle_grpc"}


def refusal(root, work, mutation):
    """The first error that the broken code gives, or none if it passes."""
    name, file, old, new = mutation
    package = file.split("/")[0]
    trial = f"{CRATES[package]}.dev"
    runfiles = root / "bazel-bin" / package / f"{trial}.runfiles"
    copy = pathlib.Path(tempfile.mkdtemp(dir=work))
    shutil.copytree(runfiles / "_main", copy / "_main")
    for entry in runfiles.iterdir():
        if entry.name not in ("_main", "MANIFEST"):
            (copy / entry.name).symlink_to(entry)
    path = copy / "_main" / file
    source = path.read_text()
    if source.count(old) != 1:
        return f"BAD MUTATION: its text is there {source.count(old)} times"
    source = source.replace(old, new)
    path.chmod(0o644)
    path.write_text(source)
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
    return errors[0] if errors else output[:300]


def main():
    root = pathlib.Path(__file__).resolve().parent.parent
    word = sys.argv[1] if len(sys.argv) > 1 else ""
    chosen = [mutation for mutation in MUTATIONS if word in mutation[0]]
    for package, crate in CRATES.items():
        subprocess.run(["bazel", "run", "--ui_event_filters=-info", "--noshow_progress", f"//{package}:{crate}.dev"],
                       cwd=root, check=True, stdout=subprocess.DEVNULL)
    missed = 0
    with tempfile.TemporaryDirectory() as work, concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as pool:
        for mutation, error in zip(chosen, pool.map(lambda it: refusal(root, work, it), chosen)):
            if error is None or error.startswith("BAD"):
                missed += 1
                print(f"MISSED   {mutation[0]}: {error or 'the broken code passes'}")
            else:
                print(f"refused  {mutation[0]}\n           {error[:150]}")
    print(f"{len(chosen) - missed} of {len(chosen)} broken versions were refused")
    sys.exit(missed != 0)


main()
