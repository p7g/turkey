"""Which module the file the compiler is given is loaded as.

A file under the library is the library module its path names, a program's
own `Prelude.gob` is the program's `Prelude`, and any other file is `Main`
(`Modules.loadEntry`). Which one a file is depends on where it is, and not
on how the command line spells its path or where the command runs.
"""

from __future__ import annotations

import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests import bootc, toolchain

REPO_ROOT = Path(__file__).resolve().parents[1]
LIBRARY = REPO_ROOT / "lib"

PRELUDE = """\
export (.., module Turkey (..))

import Turkey
import Turkey (..)

fun helper() -> Int = 1
"""


def check(path: str | Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        toolchain.command(bootc.binary(), "check", str(path)), cwd=cwd,
        env=dict(os.environ, TURKEY_LIB=str(LIBRARY)),
        capture_output=True, text=True, timeout=600)


def said(result: subprocess.CompletedProcess[str]) -> tuple[int, str]:
    return result.returncode, result.stdout + result.stderr


def test_every_library_file_checks_as_the_entry() -> None:
    files = sorted(LIBRARY.rglob("*.gob"))
    assert len(files) > 100
    with ThreadPoolExecutor(os.cpu_count() or 1) as pool:
        results = pool.map(lambda file: check(file.relative_to(REPO_ROOT), REPO_ROOT), files)
    # The library is its own code here, so its checks' findings are printed:
    # warnings, which fail nothing.
    failed = {str(file.relative_to(REPO_ROOT)): said(result)
              for file, result in zip(files, results)
              if result.returncode != 0 or "error" in result.stdout + result.stderr}
    assert failed == {}


def test_a_library_file_is_the_same_module_from_any_working_directory(tmp_path: Path) -> None:
    # The library's root is one of the roots here in three spellings: the
    # entry's own directory, a directory above it, and neither.
    assert said(check("Prelude.gob", LIBRARY)) == (0, "")
    assert said(check("lib/Prelude.gob", REPO_ROOT)) == (0, "")
    assert said(check("Option.gob", LIBRARY / "Data")) == (0, "")
    assert said(check("./Data/Option.gob", LIBRARY)) == (0, "")
    assert said(check(LIBRARY / "Data" / "Option.gob", tmp_path)) == (0, "")
    # A module the Prelude does not reach, which imports the implementation's.
    assert said(check(LIBRARY / "JSON.gob", tmp_path)) == (0, "")
    # Through a link to the library, the file is still the library's.
    (tmp_path / "linked").symlink_to(LIBRARY)
    assert said(check("linked/Data/Option.gob", tmp_path)) == (0, "")


def test_a_library_modules_main_is_not_an_entry_point() -> None:
    # The startup module's `main` is what C calls, with C's arguments.
    assert said(check("lib/Turkey/Entry.gob", REPO_ROOT)) == (0, "")


def test_a_programs_own_prelude_checks_as_the_entry(tmp_path: Path) -> None:
    (tmp_path / "Prelude.gob").write_text(PRELUDE)
    assert said(check("Prelude.gob", tmp_path)) == (0, "")
    assert said(check(tmp_path / "Prelude.gob", REPO_ROOT)) == (0, "")
    # Beside a program that uses it, each file checks as the entry.
    (tmp_path / "Main.gob").write_text("fun main() {\n\tprint(helper())\n}\n")
    assert said(check("Main.gob", tmp_path)) == (0, "")
    assert said(check("Prelude.gob", tmp_path)) == (0, "")


def test_a_programs_own_prelude_has_no_implicit_prelude(tmp_path: Path) -> None:
    (tmp_path / "Prelude.gob").write_text("export (..)\n\nfun helper() -> Int = 1\n")
    assert said(check("Prelude.gob", tmp_path)) == (
        1, "Prelude.gob:3:17: type error: unknown type 'Int'\n")
    # As it has none when another module of the program is the entry.
    (tmp_path / "Main.gob").write_text("fun main() {}\n")
    assert said(check("Main.gob", tmp_path)) == (
        1, "Prelude.gob:3:17: type error: unknown type 'Int'\n")


def test_a_file_named_prelude_below_a_root_is_an_ordinary_module_to_its_importers(
        tmp_path: Path) -> None:
    # Only a `Prelude.gob` directly in a root is that root's Prelude. With
    # `Main.gob` as the entry the root is its directory, so `App/Prelude.gob`
    # is the module `App.Prelude`: it has the implicit Prelude, and `Main`
    # does not get it in place of the library's.
    (tmp_path / "App").mkdir()
    (tmp_path / "App" / "Prelude.gob").write_text("export (one)\n\nfun one() -> Int = 1\n")
    (tmp_path / "Main.gob").write_text(
        "import App.Prelude (one)\n\nfun main() {\n\tprint(one())\n}\n")
    assert said(check("Main.gob", tmp_path)) == (0, "")
