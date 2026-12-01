"""`Turkey.Modules` reading modules from open documents before the disk.

The loader is a compiler module, so a driver beside a `Turkey` link to
`src/Turkey/` imports it, as `turkey` itself does, and opens documents the way
a language server would.

* An entry given as text with no file, `untitled:Untitled-1`, imports a library
  module and a second document that no file holds. Each has a mistake in an
  import, and each diagnostic names its document as the driver named it.
* A document shadows the file on disk that has its path, whether the driver
  names it by that path or by the `file:` URI of it.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests import bootc, toolchain

DRIVER = """\
import System.Env as Env
import Turkey.Diag as Diag
import Turkey.Modules as Modules
import Turkey.Source (Source(..))

fun main() {
    let args = Env.args()
    let mode = args[0]
    let root = args[1]
    let library = Option.unwrapOr(Env.get("TURKEY_LIB"), "")
    let l = Modules.newLoader([root, library])
    match mode {
        "untitled" -> {
            Modules.openDocument(
                l,
                "file://" + root + "/Helper.gob",
                "export (f)\\nimport Data.String (noSuchHelperName)\\nfun f() = 1\\n",
            )
            let entry = "import Turkey.Heap (noSuchEntryName)\\nimport Helper (f)\\nfun main() = print(f())\\n"
            let _ = Modules.loadEntry(l, Source { name = "untitled:Untitled-1", text = entry }, "Main")
            Diag.stopOnErrors()
        }
        _ -> {
            Modules.openDocument(l, args[2], "export (g)\\nfun g() = 2\\n")
            let entry = "import Helper (g)\\nfun main() = print(g())\\n"
            let _ = Modules.loadEntry(l, Source { name = root + "/Main.gob", text = entry }, "Main")
            Diag.stopOnErrors()
            match Map.get(l.modules, "Helper") {
                Some(helper) -> print(helper.file + "|" + helper.text)
                None -> error("Helper was not loaded")
            }
        }
    }
}
"""


@pytest.fixture(scope="module")
def driver(tmp_path_factory) -> Path:
    work = tmp_path_factory.mktemp("documents")
    (work / "Turkey").symlink_to(bootc.REPO_ROOT / "src" / "Turkey")
    (work / "Main.gob").write_text(DRIVER, encoding="utf-8")
    built = work / "documents"
    result = subprocess.run(
        toolchain.command(bootc.binary(), "build", "Main.gob", "-o", str(built)),
        cwd=work, capture_output=True, text=True, timeout=600,
        env=dict(os.environ, TURKEY_LIB=str(bootc.REPO_ROOT / "lib")))
    assert result.returncode == 0, result.stderr
    return built


def _run(driver: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(driver), *args], capture_output=True, text=True, timeout=60,
        env=dict(os.environ, TURKEY_LIB=str(bootc.REPO_ROOT / "lib")))


def test_an_entry_with_no_file_and_an_unsaved_module_are_named_as_given(
        driver: Path, tmp_path: Path) -> None:
    """Nothing is on disk under `tmp_path`: the entry and `Helper` exist only
    as text, and the library module they import is the one file read."""
    result = _run(driver, "untitled", str(tmp_path))
    assert result.returncode == 1, result.stderr
    assert "untitled:Untitled-1:1:" in result.stderr, result.stderr
    assert "Turkey.Heap" in result.stderr
    assert f"file://{tmp_path}/Helper.gob:2:" in result.stderr, result.stderr
    assert "noSuchHelperName" in result.stderr


@pytest.mark.parametrize("naming", ["path", "uri"])
def test_an_open_document_shadows_the_file_with_its_path(
        driver: Path, tmp_path: Path, naming: str) -> None:
    (tmp_path / "Helper.gob").write_text("export (f)\nfun f() = 1\n", encoding="utf-8")
    name = f"{tmp_path}/./sub/../Helper.gob"
    if naming == "uri":
        name = f"file://{tmp_path}/Helper.gob"
    result = _run(driver, "shadow", str(tmp_path), name)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{name}|export (g)\nfun g() = 2\n\n"


def test_without_the_document_the_file_on_disk_is_read(
        driver: Path, tmp_path: Path) -> None:
    (tmp_path / "Helper.gob").write_text("export (g)\nfun g() = 3\n", encoding="utf-8")
    result = _run(driver, "shadow", str(tmp_path), "untitled:Elsewhere")
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{tmp_path}/Helper.gob|export (g)\nfun g() = 3\n\n"
