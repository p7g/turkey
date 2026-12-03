"""`turkey run`: build a program, from a file or standard input, and become it.

Each test runs `turkey run` with its cache in the test's own directory, so the
executables it writes are where the test can see them.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from tests import bootc, toolchain

PROGRAM = """\
import Shapes.Circle as Circle
import System.Env as Env
import System.IO as IO

fun main() {
    print("name " + show(Env.programName()))
    print("args " + show(Env.args()))
    print("area " + show(Circle.area(2)))
    match IO.readAll(IO.stdin()) {
        Right(b) -> print("stdin " + show(len(b)))
        Left(e)  -> print(e)
    }
    Env.exit(7)
}
"""

CIRCLE = """\
export (area)

fun area(r : Int) -> Int = 3 * r * r
"""


def turkey_run(tmp_path: Path, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    (tmp_path / "Shapes").mkdir(exist_ok=True)
    (tmp_path / "Shapes" / "Circle.gob").write_text(CIRCLE)
    # The suite names the library relative to the repository root, and this
    # runs elsewhere.
    environment = dict(os.environ, TURKEY_LIB=str(bootc.REPO_ROOT / "lib"),
                       XDG_CACHE_HOME=str(tmp_path / "cache"))
    return subprocess.run(
        toolchain.command(bootc.binary(), "run", *args),
        cwd=tmp_path, env=environment, input=stdin, capture_output=True, text=True,
        timeout=120)


def cached(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in (tmp_path / "cache" / "turkey" / "run").glob("*/*"))


def test_a_file_runs_with_every_argument_after_it_and_its_own_status(tmp_path: Path) -> None:
    (tmp_path / "main.gob").write_text(PROGRAM)
    result = turkey_run(tmp_path, "main.gob", "-x", "--", "--y", "z", stdin="abc\n")
    assert result.returncode == 7, result.stderr
    assert result.stdout == 'name Some("./main")\nargs ["-x", "--", "--y", "z"]\narea 12\nstdin 4\n'
    assert cached(tmp_path) == ["main"]
    # The same file again overwrites the executable it left.
    assert turkey_run(tmp_path, "main.gob").returncode == 7
    assert cached(tmp_path) == ["main"]


def test_standard_input_is_a_program_in_the_working_directory(tmp_path: Path) -> None:
    result = turkey_run(tmp_path, "-", "a", stdin=PROGRAM)
    assert result.returncode == 7, result.stderr
    # The program's standard input was its text, all read by `turkey`.
    assert result.stdout == 'name Some("./main")\nargs ["a"]\narea 12\nstdin 0\n'
    assert cached(tmp_path) == ["main"]


def test_a_program_that_does_not_compile_is_not_run(tmp_path: Path) -> None:
    result = turkey_run(tmp_path, "-", stdin='fun main() {\n    print(1 + "x")\n}\n')
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("<stdin>:2:11: type error:")


def test_options_before_the_file_are_turkeys(tmp_path: Path) -> None:
    source = "fun main() {\n    let x = 1\n    print(\"ran\")\n}\n"
    warned = turkey_run(tmp_path, "-", stdin=source)
    assert warned.returncode == 0, warned.stderr
    assert warned.stdout == "ran\n"
    assert "[unused-variable]" in warned.stderr
    denied = turkey_run(tmp_path, "--deny", "unused-variable", "-", stdin=source)
    assert denied.returncode != 0
    assert denied.stdout == ""


def test_what_run_cannot_do_is_refused(tmp_path: Path) -> None:
    (tmp_path / "main.gob").write_text(PROGRAM)
    for flags, message in [
        (["-o", "out"], "'turkey run' takes no -o"),
        (["-S"], "'turkey run' takes no -S"),
        (["--dump", "core"], "'turkey run' takes no --dump"),
        (["--target", "wasm32-wasi"], "'turkey run' runs the program on this machine"),
    ]:
        result = turkey_run(tmp_path, *flags, "main.gob")
        assert result.returncode == 2
        assert result.stderr.startswith("turkey: " + message), result.stderr
