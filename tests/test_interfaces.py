"""What `Turkey.Frontend` records in a module's interface once its types are
checked.

The front end is a compiler module, so a driver beside a `Turkey` link to
`src/Turkey/` imports it, as `turkey` itself does, checks a program and prints
each of the program's own modules with whether it is sealed.

A module is sealed when nothing checked after its component can change the
type of anything it declares. One that leaves the type of a top-level binding
to the modules that use it is not.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests import bootc, toolchain

DRIVER = """\
import System.Env as Env
import System.File as File
import Turkey.Build as Build
import Turkey.Diag (Diag(..), Printed(..))
import Turkey.Frontend as Frontend
import Turkey.Frontend (Debug(..), Request(..), Settings(..))
import Turkey.Lint as Lint
import Turkey.Modules (Module(..), Interface(..))
import Turkey.Source (Source(..))
import Turkey.Target as Target

fun main() {
    let root = Env.args()[0]
    let path = root + "/Main.gob"
    let text = match File.readText(path) {
        Right(t) -> t
        Left(_)  -> error("cannot read " + path)
    }
    let checking = Frontend.checkDocuments(Request {
        settings = Settings {
            target               = Target.host()
            build                = Build.plain
            timings              = False
            debug                = NoDebug
            linting              = False
            typesFormat          = None
            levels               = Lint.defaultLevels()
            recordingDefinitions = False
            documenting          = False
        }
        roots      = [root]
        library    = Option.unwrapOr(Env.get("TURKEY_LIB"), "")
        libraryOwn = False
        entry      = Source { name = path, text = text }
        documents  = []
    })
    for d in checking.diagnostics { print(d.diag.message) }
    let Some(loaded) = checking.loaded else { return }
    for group in loaded.groups {
        for m in group {
            if !m.library { print(m.name + " sealed=" + show(m.interface.sealed)) }
        }
    }
}
"""


@pytest.fixture(scope="module")
def driver(tmp_path_factory) -> Path:
    work = tmp_path_factory.mktemp("interfaces")
    (work / "Turkey").symlink_to(bootc.REPO_ROOT / "src" / "Turkey")
    (work / "Main.gob").write_text(DRIVER, encoding="utf-8")
    built = work / "interfaces"
    result = subprocess.run(
        toolchain.command(bootc.binary(), "build", "Main.gob", "-o", str(built)),
        cwd=work, capture_output=True, text=True, timeout=600,
        env=dict(os.environ, TURKEY_LIB=str(bootc.REPO_ROOT / "lib")))
    assert result.returncode == 0, result.stderr
    return built


def _sealed(driver: Path, root: Path) -> list[str]:
    result = subprocess.run(
        [str(driver), str(root)], capture_output=True, text=True, timeout=60,
        env=dict(os.environ, TURKEY_LIB=str(bootc.REPO_ROOT / "lib")))
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def test_a_module_whose_types_are_all_decided_is_sealed(driver: Path, tmp_path: Path) -> None:
    (tmp_path / "Counts.gob").write_text(
        "export (count, Tally(..))\n\n"
        "type Tally = Tally(Int)\n\n"
        "let start = 3\n\n"
        "fun count(t : Tally) -> Int {\n    let Tally(n) = t\n    n + start\n}\n",
        encoding="utf-8")
    (tmp_path / "Main.gob").write_text(
        "import Counts (count, Tally(..))\n\nfun main() {\n    print(count(Tally(4)))\n}\n",
        encoding="utf-8")
    assert _sealed(driver, tmp_path) == ["Counts sealed=True", "Main sealed=True"]


def test_a_binding_its_importer_decides_leaves_its_module_unsealed(
        driver: Path, tmp_path: Path) -> None:
    """`Shelves.shelf` is a `Vec` of something `Shelves` never says: the value
    restriction keeps it from being generalized, and `Main` decides it."""
    (tmp_path / "Shelves.gob").write_text(
        "export (shelf)\n\nlet shelf = Vec.new(4)\n", encoding="utf-8")
    (tmp_path / "Main.gob").write_text(
        "import Shelves (shelf)\n\nfun main() {\n    Vec.push(shelf, 1)\n    print(len(shelf))\n}\n",
        encoding="utf-8")
    assert _sealed(driver, tmp_path) == ["Shelves sealed=False", "Main sealed=True"]


def test_a_function_that_writes_no_types_is_sealed(driver: Path, tmp_path: Path) -> None:
    """`first` writes no types, and nothing uses the parameter it drops. That
    parameter's type is a value's type all the same, so its kind is decided
    and no importer has a say in the type of `first`."""
    (tmp_path / "Picks.gob").write_text(
        "export (first)\n\nfun first(x, y) = x\n", encoding="utf-8")
    (tmp_path / "Main.gob").write_text(
        "import Picks (first)\n\nfun main() {\n    print(first(1, \"one\"))\n}\n",
        encoding="utf-8")
    assert _sealed(driver, tmp_path) == ["Picks sealed=True", "Main sealed=True"]


def test_a_function_that_writes_its_types_is_sealed(driver: Path, tmp_path: Path) -> None:
    (tmp_path / "Picks.gob").write_text(
        "export (first)\n\nfun first(x : a, y : b) -> a = x\n", encoding="utf-8")
    (tmp_path / "Main.gob").write_text(
        "import Picks (first)\n\nfun main() {\n    print(first(1, \"one\"))\n}\n",
        encoding="utf-8")
    assert _sealed(driver, tmp_path) == ["Picks sealed=True", "Main sealed=True"]


def test_a_type_variable_of_undecided_kind_leaves_its_module_unsealed(
        driver: Path, tmp_path: Path) -> None:
    """`same` takes an `f a`, and nothing in `Wraps` decides what kind of type
    `a` is: no value has the type `a`. `Main` uses it at a type constructor."""
    (tmp_path / "Wraps.gob").write_text(
        "export (same)\n\nfun same(x : f a) -> f a = x\n", encoding="utf-8")
    (tmp_path / "Main.gob").write_text(
        "import Wraps (same)\n\ntype Over g = Over(g Int)\n\n"
        "fun main() {\n    let Over(inner) = same(Over(Some(3)))\n    print(inner)\n}\n",
        encoding="utf-8")
    assert _sealed(driver, tmp_path) == ["Wraps sealed=False", "Main sealed=True"]
