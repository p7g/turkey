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
import System.File as File
import Turkey.Diag as Diag
import Turkey.Modules as Modules
import Turkey.Source (Source(..))

-- One compile's session: a stopped load ends the process as `turkey` does.
fun main() = Diag.withSession(fun() {
    run()
    Diag.exitIfStopped()
})

fun run() {
    let args = Env.args()
    let mode = args[0]
    let root = args[1]
    let library = Option.unwrapOr(Env.get("TURKEY_LIB"), "")
    let l = Modules.newLoader(if mode == "libentry" { [".", root] } else { [root, library] })
    match mode {
        "untitled" -> {
            let _ = Modules.openDocument(
                l,
                "file://" + root + "/Helper.gob",
                "export (f)\\nimport Data.String (noSuchHelperName)\\nfun f() = 1\\n",
            )
            let entry = "import Turkey.Heap (noSuchEntryName)\\nimport Helper (f)\\nfun main() = print(f())\\n"
            let _ = Modules.loadEntry(l, Source { name = "untitled:Untitled-1", text = entry }, "Main")
            Diag.stopOnErrors()
        }
        "paths" -> {
            for var i = 2; i < len(args); i = i + 1 {
                let name = args[i]
                print(show(Modules.documentPath(name)) + " " + show(Modules.openDocument(l, name, "")))
            }
        }
        "twice" -> {
            let _ = Modules.openDocument(l, "file://" + root + "/Helper.gob", "export (f)\\nfun f() = 1\\n")
            let _ = Modules.openDocument(l, root + "/x/../Helper.gob", "export (g)\\nfun g() = 2\\n")
            let _ = Modules.loadEntry(l, Source { name = root + "/Main.gob", text = "import Helper (g)\\nfun main() = print(g())\\n" }, "Main")
            Diag.stopOnErrors()
            for m in l.order { if String.startsWith(m.file, root) { print(m.file) } }
        }
        "itself" -> {
            let text = "import Tool\\nfun main() = print(1)\\n"
            let _ = Modules.openDocument(l, "file://" + root + "/Tool.gob", text)
            let _ = Modules.loadEntry(l, Source { name = root + "/Tool.gob", text = text }, "Main")
            Diag.stopOnErrors()
        }
        "entryuri" -> {
            -- The entry is named by a URI, and `Helper`, which imports it, is
            -- a document if `args[2]` says so and a file otherwise.
            if args[2] == "open" {
                let _ = Modules.openDocument(l, root + "/Helper.gob", "export (h)\\nimport Tool\\nfun h() = 1\\n")
            }
            let text = "import Helper (h)\\nfun main() = print(h())\\n"
            let _ = Modules.loadEntry(l, Source { name = "file://" + root + "/Tool.gob", text = text }, "Main")
            Diag.stopOnErrors()
        }
        "diskonly" -> {
            let text = "import Tool\\nfun main() = print(1)\\n"
            let _ = Modules.loadEntry(l, Source { name = "./Tool.gob", text = text }, "Main")
            Diag.stopOnErrors()
        }
        "libentry" -> {
            -- `args[2]` is the library's own `Data/Vec.gob`, as an absolute path.
            let text = match File.readText(args[2]) {
                Right(t) -> t
                Left(_)  -> error("cannot read " + args[2])
            }
            let _ = Modules.loadEntry(l, Source { name = args[2], text = text }, "Main")
            Diag.stopOnErrors()
        }
        "samepath" -> {
            let _ = Modules.openDocument(l, "file://" + root + "/Main.gob", "this is not a program")
            let text = "fun main() = print(1)\\n"
            let Some(m) = Modules.loadEntry(l, Source { name = root + "/Main.gob", text = text }, "Main") else {
                return
            }
            Diag.stopOnErrors()
            print(m.text)
        }
        "shadows" -> {
            -- `args[2]` is the entry's text, then come documents as name, text.
            for var i = 3; i + 1 < len(args); i = i + 2 {
                let _ = Modules.openDocument(l, args[i], args[i + 1])
            }
            let _ = Modules.loadEntry(l, Source { name = root + "/Main.gob", text = args[2] }, "Main")
            Diag.stopOnErrors()
            for m in l.order {
                if String.startsWith(m.file, "file:") { print(m.file + " library=" + show(m.library)) }
            }
        }
        _ -> {
            let _ = Modules.openDocument(l, args[2], "export (g)\\nfun g() = 2\\n")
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


def _paths(driver: Path, root: Path, *names: str) -> list[str]:
    result = subprocess.run(
        [str(driver), "paths", str(root), *names], capture_output=True, text=True,
        timeout=60, cwd=root, env=dict(os.environ, TURKEY_LIB=str(bootc.REPO_ROOT / "lib")))
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


@pytest.mark.parametrize("name, path", [
    ("file:///ws/A.gob", "/ws/A.gob"),
    ("file://localhost/ws/A.gob", "/ws/A.gob"),
    ("FILE:///ws/A.gob", "/ws/A.gob"),
    ("file:///ws/My%20Mod.gob", "/ws/My Mod.gob"),
    ("file:///ws/caf%C3%A9.gob", "/ws/café.gob"),
    ("file:///ws/./sub/../A.gob", "/ws/A.gob"),
    ("/ws//sub/../A.gob", "/ws/A.gob"),
])
def test_a_name_has_the_absolute_path_it_names(driver: Path, tmp_path: Path,
                                               name: str, path: str) -> None:
    assert _paths(driver, tmp_path, name) == [f'Some("{path}") True']


def test_a_relative_path_is_taken_against_the_working_directory(
        driver: Path, tmp_path: Path) -> None:
    here = os.path.realpath(tmp_path)
    assert _paths(driver, tmp_path, "sub/A.gob") == [f'Some("{here}/sub/A.gob") True']


@pytest.mark.parametrize("name", [
    "untitled:Untitled-1",
    "file://example.com/ws/A.gob",
    "file:///ws/a%zz.gob",
    "file:///ws/My Mod.gob",
    "file:///ws/café.gob",
    "file:///a%2Fb",
    "file:///ws/A.gob?x=1",
    "file:///ws/A.gob#top",
    "file:rel/x",
    "file:///",
    "file://",
    "file:",
    "https://example.com/A.gob",
])
def test_a_name_with_no_path_is_not_opened(driver: Path, tmp_path: Path, name: str) -> None:
    assert _paths(driver, tmp_path, name) == ["None False"]


def test_the_later_name_for_one_path_wins(driver: Path, tmp_path: Path) -> None:
    result = _run(driver, "twice", str(tmp_path))
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{tmp_path}/x/../Helper.gob\n{tmp_path}/Main.gob\n"


def test_an_import_of_the_entry_by_another_name_is_refused(
        driver: Path, tmp_path: Path) -> None:
    """The entry is named by a path and the open document at the same path by
    a `file:` URI; importing `Tool` would load the entry as a second module."""
    result = _run(driver, "itself", str(tmp_path))
    assert result.returncode == 1
    assert "the entry cannot be imported" in result.stderr, result.stderr


MINE = "export (mine)\nfun mine() = 1\n"
USES_MINE = "import Base64 (mine)\nfun main() = print(mine())\n"


def _shadows(driver: Path, root: Path, entry: str, *documents: str) -> subprocess.CompletedProcess:
    return _run(driver, "shadows", str(root), entry, *documents)


def test_an_unsaved_module_of_the_program_beats_the_library_one(
        driver: Path, tmp_path: Path) -> None:
    """The library has `Base64`. With no file under `tmp_path`, a document
    there is still the program's module of that name, as it is once saved."""
    document = f"file://{tmp_path}/Base64.gob"
    result = _shadows(driver, tmp_path, USES_MINE, document, MINE)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{document} library=False\n"
    (tmp_path / "Base64.gob").write_text(MINE, encoding="utf-8")
    saved = _shadows(driver, tmp_path, USES_MINE, document, MINE)
    assert saved.stdout == result.stdout


def test_a_document_under_the_library_root_is_a_library_module(
        driver: Path, tmp_path: Path) -> None:
    """`Zzz` is no file of the library, and the library module `Yyy`, which is
    only a document too, imports it."""
    library = bootc.REPO_ROOT / "lib"
    yyy, zzz = f"file://{library}/Yyy.gob", f"file://{library}/Zzz.gob"
    entry = "import Yyy (y)\nfun main() = print(y())\n"
    result = _shadows(driver, tmp_path, entry,
                      yyy, "export (y)\nimport Zzz (z)\nfun y() = z()\n",
                      zzz, "export (z)\nfun z() = 1\n")
    assert result.returncode == 0, result.stderr
    assert sorted(result.stdout.splitlines()) == sorted(
        [f"{yyy} library=True", f"{zzz} library=True"])


@pytest.mark.parametrize("saved", [False, True], ids=["unsaved", "saved"])
@pytest.mark.parametrize("helper", ["open", "disk"])
def test_an_entry_named_by_a_uri_is_refused_as_an_import(
        driver: Path, tmp_path: Path, saved: bool, helper: str) -> None:
    """The answer is the same whether the entry's file is saved and whether
    another document is open."""
    if saved:
        (tmp_path / "Tool.gob").write_text("fun other() = 1\n", encoding="utf-8")
    if helper == "disk":
        (tmp_path / "Helper.gob").write_text(
            "export (h)\nimport Tool\nfun h() = 1\n", encoding="utf-8")
    result = _run(driver, "entryuri", str(tmp_path), helper)
    assert result.returncode == 1
    assert "the entry cannot be imported" in result.stderr, result.stderr


def test_an_unsaved_module_spelled_in_another_case_says_so(
        driver: Path, tmp_path: Path) -> None:
    document = f"file://{tmp_path}/data/Foo.gob"
    result = _shadows(driver, tmp_path, "import Data.Foo\nfun main() = 0\n",
                      document, "export (x)\nfun x() = 1\n")
    assert result.returncode == 1
    assert f"'{document}' differs from its name only in case" in result.stderr, result.stderr


def _in(driver: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(driver), *args], capture_output=True, text=True, timeout=60, cwd=cwd,
        env=dict(os.environ, TURKEY_LIB=str(bootc.REPO_ROOT / "lib")))


def test_a_program_read_from_disk_quotes_the_entry_as_it_always_has(
        driver: Path, tmp_path: Path) -> None:
    """With no document open, the refusal quotes the file beside the entry
    without the `./` the entry was named with."""
    (tmp_path / "Tool.gob").write_text("fun other() = 1\n", encoding="utf-8")
    result = _in(driver, tmp_path, "diskonly", ".")
    assert result.returncode == 1
    assert "'Tool.gob' is the entry module" in result.stderr, result.stderr


def test_an_entry_inside_the_library_is_loaded_twice_from_disk(
        driver: Path, tmp_path: Path) -> None:
    """With no document open, an entry that is a library file named by an
    absolute path and a library root named relatively compare by spelling, so
    the Prelude's import of that file is a second module, not a refusal of the
    entry. (The entry itself is refused for the library's own imports of
    `Turkey.*`, which a program may not make.)"""
    vec = bootc.REPO_ROOT / "lib" / "Data" / "Vec.gob"
    result = _in(driver, bootc.REPO_ROOT, "libentry", "lib", str(vec))
    assert "the entry cannot be imported" not in result.stderr, result.stderr
    assert "is part of the implementation" in result.stderr, result.stderr


def test_the_entry_text_wins_over_a_document_of_its_path(
        driver: Path, tmp_path: Path) -> None:
    result = _run(driver, "samepath", str(tmp_path))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "fun main() = print(1)\n\n"
