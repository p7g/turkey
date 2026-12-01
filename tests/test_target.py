"""`Target.os` and `Target.arch`, and the `--target` option that sets them.

What a program can observe is in `docs/ref/modules.md`, whose examples
the harness runs (`sh scripts/test.sh docs/ref/modules.md`). Here: the command line, the claim the reference makes
about compiling -- that only the chosen target's arm of a `match Target.os`
survives to be compiled -- and that each target's output is what its
assembler accepts.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import bootc, lang, toolchain

MATCHES = """\
import Target (OS(..), Arch(..))
import Target as Target

fun signalName(n : Int) -> String = match Target.os {
    Darwin -> if n == 10 { "SIGBUS" } else { "other" }
    Linux -> if n == 7 { "SIGBUS" } else { "other" }
    Wasi -> "other"
}

fun wordBytes() -> Int = match Target.arch {
    Arm64 -> 8
    Wasm32 -> 8
}

fun main() {
    print(signalName(10))
    print(signalName(7))
    print(wordBytes())
}
"""

# What `MATCHES` prints compiled for each target: `turkey`'s default is the
# target it was built for, which is what `$TURKEY_CC` links for.
MATCHED = {"arm64-darwin": "SIGBUS\nother\n8\n",
           "arm64-linux": "other\nSIGBUS\n8\n"}

SOURCE = bootc.REPO_ROOT / "tests" / "programs" / "constant_globals.gob"


def _boot(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(toolchain.command(bootc.binary(), *args),
                          cwd=bootc.REPO_ROOT, capture_output=True)


def test_the_default_is_the_host() -> None:
    chosen = _boot(*bootc.argv("asm"), "--target", toolchain.target(), str(SOURCE))
    default = _boot(*bootc.argv("asm"), str(SOURCE))
    assert chosen.returncode == 0, chosen.stderr
    assert chosen.stdout == default.stdout


def test_an_unknown_target_is_refused() -> None:
    result = _boot("check", "--target", "x86_64-linux", str(SOURCE))
    assert result.returncode == 2
    assert result.stderr.decode() == (
        "turkey: unknown target 'x86_64-linux'; supported: arm64-darwin, "
        "arm64-linux, wasm32-wasi\n")


def test_wasm_is_checked_lowered_and_written(tmp_path: Path) -> None:
    """`wasm32-wasi` runs the front end, the lowering to the low IR and the
    wasm backend, and writes a module (`tests/test_wasm_programs.py` runs
    them)."""
    checked = _boot("check", "--target", "wasm32-wasi", str(SOURCE))
    assert checked.returncode == 0, checked.stderr
    out = tmp_path / "out.wasm"
    lowered = _boot("build", "--target", "wasm32-wasi", "--dump", "ssa", "-o", str(out),
                    str(SOURCE))
    assert lowered.returncode == 0, lowered.stderr
    assert b"global $" in lowered.stdout
    assert out.read_bytes()[:8] == bytes.fromhex("0061736d01000000")


# What a wasm program does through the runtime's WASI layer (`Turkey.Wasi`):
# print, read and write files, list a directory, read its arguments and its
# environment, and time itself.
WASI_PROGRAM = """\
import System.Env as Env
import System.File as File
import Time.Duration as Duration
import Time.Stopwatch as Stopwatch

fun main() {
    let watch = Stopwatch.start()
    for a in Env.args() { print(a) }
    print(Env.get("HOME"))
    if let Left(e) = File.writeText("out.txt", "written") { print(show(e)) }
    print(File.readText("out.txt"))
    print(File.listPath("."))
    let _ = File.removeFile("out.txt")
    print(Duration.toNanos(Stopwatch.elapsed(watch)) >= 0)
}
"""


@pytest.mark.parametrize("source", ["program", "compiler"])
def test_wasm_reaches_no_unsupported_call(tmp_path: Path, source: str) -> None:
    """Every call a wasm program makes into the system is a WASI import, which
    the compile checks before the backend runs, and nothing it can reach panics as
    unsupported on the target: no `Process.unsupported` is left in its low IR.
    The compiler itself is such a program."""
    if source == "program":
        path = tmp_path / "Main.gob"
        path.write_text(WASI_PROGRAM, encoding="utf-8")
    else:
        path = bootc.REPO_ROOT / "src" / "Main.gob"
    lowered = _boot("build", "--target", "wasm32-wasi", "--dump", "ssa",
                    "-o", str(tmp_path / "out.wasm"), str(path))
    assert lowered.returncode == 0, lowered.stderr.decode()
    assert b"call &fd_write" in lowered.stdout
    assert b"unsupported on wasm32-wasi" not in lowered.stdout


def test_wasm_reaches_the_unsupported_call_a_lookup_makes(tmp_path: Path) -> None:
    """A program that looks a name up on wasm32-wasi is the one that reaches
    the panic: the system resolver is built by the lookup, not by importing
    `Net`, so the test above sees no panic in a program that only imports it."""
    path = tmp_path / "Main.gob"
    path.write_text("import Net\n\nfun main() { print(Net.lookupUnbounded(\"localhost\")) }\n",
                    encoding="utf-8")
    lowered = _boot("build", "--target", "wasm32-wasi", "--dump", "ssa",
                    "-o", str(tmp_path / "out.wasm"), str(path))
    assert lowered.returncode == 0, lowered.stderr.decode()
    assert b"unsupported on wasm32-wasi" in lowered.stdout


def test_target_without_a_value_is_refused() -> None:
    result = _boot("check", str(SOURCE), "--target")
    assert result.returncode == 2
    assert result.stderr.decode() == "turkey: --target needs a value\n"


def test_a_target_match_runs_the_chosen_arm() -> None:
    assert lang.output(MATCHES) == MATCHED[toolchain.target()]


def test_a_target_match_is_decided_before_lowering() -> None:
    """Nothing reads `Target.os` or `Target.arch` once the optimizer has run,
    and no `match` on either is left to compile: no constructor of `OS` or
    `Arch` is left either. Not "no `match` at all", since `print`'s body is
    inlined here and takes a `String` apart."""
    result = lang.dump("opt", MATCHES)
    assert result.code == 0, result.stderr
    assert "Target#" not in result.stdout


# Each target's arm calls the errno accessor only that target's libc defines.
# A `foreign` declaration may appear only in a module of the library the
# compiler lists, so this one is written into `lib/` for the test's duration
# and named through `TURKEY_TEST_FOREIGN`.
ERRNO = """\
export (found)

import Target (OS(..))
import Target as Target

foreign "__error" fun darwinLocation() -> Prim.Ptr

foreign "__errno_location" fun linuxLocation() -> Prim.Ptr

fun location() -> Prim.Ptr = match Target.os {
    Darwin -> darwinLocation()
    Linux -> linuxLocation()
    Wasi -> Prim.ptrNull()
}

fun found() -> Bool = !Prim.ptrIsNull(location())
"""


@pytest.fixture
def errno(request: pytest.FixtureRequest,
          monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A program that asks for errno's address through `ERRNO`, whose module
    is named for the test so that parallel tests do not share it."""
    digest = hashlib.sha1(request.node.name.encode()).hexdigest()[:10]
    stem = f"Probe_target_{digest}"
    path = lang.LIB / f"{stem}.gob"
    path.write_text(ERRNO.replace("PROBE", stem), encoding="utf-8")
    monkeypatch.setenv("TURKEY_TEST_FOREIGN", stem)
    try:
        yield lang.program(f"import {stem} as Errno\n\n"
                           "fun main() {\n    print(Errno.found())\n}\n")
    finally:
        path.unlink(missing_ok=True)


def _native(entry: Path, target: str) -> str:
    result = subprocess.run(
        toolchain.command(bootc.binary(), *bootc.argv("asm"), "--target", target,
                          entry.name),
        cwd=entry.parent, env=dict(os.environ, TURKEY_LIB=str(lang.LIB)),
        capture_output=True)
    assert result.returncode == 0, result.stderr.decode()
    return result.stdout.decode()


@pytest.mark.parametrize(("target", "kept", "dropped"), [
    ("arm64-darwin", '"___error"', "__errno_location"),
    ("arm64-linux", '"__errno_location"', '"__error"'),
])
def test_only_the_chosen_targets_foreign_symbol_is_emitted(
        errno: Path, target: str, kept: str, dropped: str) -> None:
    """The other target's arm is checked and then not compiled, so its
    `foreign` symbol never reaches the output, and a link against this
    target's libc does not look for it."""
    text = _native(errno, target)
    assert kept in text
    assert dropped not in text


def test_the_other_targets_symbol_does_not_reach_the_link(errno: Path) -> None:
    assert lang.output(errno) == "True\n"


@pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")
def test_linux_output_assembles(tmp_path: Path) -> None:
    """ELF's assembler syntax: no underscore before a C name, `:lo12:` and
    `:got:` relocations, ELF section names. Assembling needs no sysroot, so
    this runs on any machine with clang."""
    assembly = tmp_path / "program.s"
    assembly.write_text(_native(SOURCE, "arm64-linux"))
    result = subprocess.run(
        ["clang", "--target=aarch64-linux-gnu", "-c", str(assembly),
         "-o", str(tmp_path / "program.o")], capture_output=True)
    assert result.returncode == 0, result.stderr.decode()
