"""`Turkey.Frontend.checkDocuments`: a check that fails returns to its caller
instead of ending the process, and the next check in the same process
reports as a fresh `turkey check` does.

`src/CompileCases.gob` checks each file it is given, one after another in one
process, and prints each check's diagnostics and status. Each failing file
stops the compile at a different place: a parse error, a type error that the
front end's check between stages stops on, and a module that cannot be
loaded.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from tests import bootc, lang, toolchain

REPO_ROOT = Path(__file__).resolve().parents[1]
DRIVER = REPO_ROOT / "src" / "CompileCases.gob"

FILES = {
    "parse_error.gob": "fun main() { print(max(1 2)) }\n",
    "type_error.gob": 'fun main() {\n\tlet x : Int = "one"\n\tprint(x)\n}\n',
    "missing_module.gob": "import Nowhere.To.Be.Found\n\nfun main() { print(1) }\n",
    "clean.gob": "fun main() { print(1) }\n",
}


def environment() -> dict[str, str]:
    # The suite names the library relative to the repository root, and these
    # run elsewhere.
    return dict(os.environ, TURKEY_LIB=str(REPO_ROOT / "lib"))


def checked_alone(tmp_path: Path, name: str) -> str:
    """What `turkey check` prints for `name`, run in a process of its own,
    and its status, in `CompileCases.gob`'s shape."""
    result = subprocess.run(
        toolchain.command(bootc.binary(), "check", name),
        cwd=tmp_path, env=environment(), capture_output=True, text=True, timeout=120)
    assert result.stdout == ""
    return result.stderr + f"status {result.returncode}\n"


def test_checks_in_one_process_match_separate_processes(tmp_path: Path) -> None:
    for name, text in FILES.items():
        (tmp_path / name).write_text(text)
    # Each failing check is followed by a clean one, so that what a stop
    # leaves behind would show in the check after it.
    order = [
        "parse_error.gob", "clean.gob",
        "type_error.gob", "clean.gob",
        "missing_module.gob", "clean.gob",
    ]
    result = lang.run(DRIVER, args=tuple(order), cwd=tmp_path, env=environment())
    assert result.code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == "".join(checked_alone(tmp_path, name) for name in order)
    # Every failing file did fail, so the comparison covers a stop.
    for name in ["parse_error.gob", "type_error.gob", "missing_module.gob"]:
        assert not checked_alone(tmp_path, name).endswith("status 0\n"), name


def test_a_quiet_check_writes_nothing(tmp_path: Path) -> None:
    for name, text in FILES.items():
        (tmp_path / name).write_text(text)
    result = lang.run(DRIVER, args=("--silent", *FILES), cwd=tmp_path, env=environment())
    assert result.code == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""
