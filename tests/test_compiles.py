"""`Turkey.Frontend.checkDocuments`: a check that fails returns to its caller
instead of ending the process, and the next check in the same process
reports as a fresh `turkey check` does.

`src/CompileCases.gob` checks each file it is given, one after another in one
process, and prints each check's diagnostics, its status and the stages that
finished. Each failing program stops the compile at a different place, and a
clean program follows each one, so that state a stop leaves behind would show
in the check after it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from tests import bootc, lang, toolchain

REPO_ROOT = Path(__file__).resolve().parents[1]
DRIVER = REPO_ROOT / "src" / "CompileCases.gob"

# Each program is a directory of modules, checked through its `Main.gob`
# unless it names another entry, with the stages a check of it finishes:
# loading (with resolution and desugaring) and checking types.
PROGRAMS: dict[str, tuple[dict[str, str | bytes], str, bool, bool]] = {
    # A parse error found at a site that returns.
    "parse_error": ({"Main.gob": "fun main() { print(max(1 2)) }\n"}, "Main.gob", False, False),
    # A module that cannot be found, imported by the entry.
    "missing_module": (
        {"Main.gob": "import Nowhere.To.Be.Found\n\nfun main() { print(1) }\n"},
        "Main.gob", False, False),
    # A module that is not UTF-8.
    "not_utf8": (
        {"Main.gob": "import Bad\n\nfun main() { print(Bad.one()) }\n",
         "Bad.gob": b"export (one)\n\nfun one() = 1 -- \xff\n"},
        "Main.gob", False, False),
    # The entry imported by the name its file would have.
    "entry_imported": (
        {"Tool.gob": "import Helper\n\nfun main() { print(Helper.h()) }\n",
         "Helper.gob": "export (h)\n\nimport Tool ()\n\nfun h() = 1\n"},
        "Tool.gob", False, False),
    # A module whose file's name differs from it only in case.
    "case_differs": (
        {"Main.gob": "import Casey\n\nfun main() { print(Casey.c()) }\n",
         "CASEY.gob": "export (c)\n\nfun c() = 1\n"},
        "Main.gob", False, False),
    # A parse error in a module the entry imports.
    "imported_parse_error": (
        {"Main.gob": "import Broken\n\nfun main() { print(Broken.f()) }\n",
         "Broken.gob": "export (f)\n\nfun f() = max(1 2)\n"},
        "Main.gob", False, False),
    # A parse error found only when an import cycle's module is read again
    # with the cycle's type names known: with `Foo` a type, `Foo(Int,)` is an
    # alias, and a one-component tuple cannot end in a comma.
    "cycle_reparse_error": (
        {"Main.gob": "import Cyc\n\nfun main() { print(1) }\n",
         "Cyc.gob": "export (T)\n\nimport Other (..)\n\ntype T = Foo(Int,)\n",
         "Other.gob": "export (Foo(..))\n\nimport Cyc ()\n\ntype Foo a = Foo(a)\n"},
        "Main.gob", False, False),
    # A type error that solving finds.
    "solve_error": (
        {"Main.gob": 'fun main() {\n\tlet x : Int = "one"\n\tprint(x)\n}\n'},
        "Main.gob", True, False),
    # A match that the exhaustiveness check refuses.
    "exhaustiveness_error": (
        {"Main.gob": "fun f(x : Option Int) -> Int = match x { Some(n) -> n }\n\n"
                     "fun main() { print(f(Some(1))) }\n"},
        "Main.gob", True, False),
    # Top-level bindings that the evaluation order refuses.
    "evaluation_order_error": (
        {"Main.gob": "let a : Int = b + 1\nlet b : Int = a\n\nfun main() { print(a) }\n"},
        "Main.gob", True, False),
    # A construct desugaring refuses, in the second of two functions that hold
    # a `?`, so the first is translated before the compile stops.
    "unsupported": (
        {"Main.gob": "fun g(o : Option Int) -> Option Int {\n\tlet a = o?\n\tSome(a + 1)\n}\n\n"
                     "fun f(o : Option Int) -> Option Int {\n\tprint([return Some(o?)])\n"
                     "\tSome(1)\n}\n\nfun main() { print(f(g(Some(1)))) }\n"},
        "Main.gob", False, False),
    # A `main` that is not an entry point.
    "main_error": ({"Main.gob": "fun main() -> Int = 1\n"}, "Main.gob", True, False),
    # A finding of the checks, which does not fail the check.
    "lint_finding": (
        {"Main.gob": "fun main() {\n\tlet unused = 4\n\tprint(1)\n}\n"},
        "Main.gob", True, True),
}

# A clean program with what a stop could leave half-done in state that
# outlives one compile: a record, a class with an instance, and two modules
# that declare the same short type name.
CLEAN = (
    {
        "Main.gob": (
            "import A\nimport B\n\n"
            "class Describe t { fun describe(t) -> String }\n\n"
            "instance Describe A.Item { fun describe(_) = \"a\" }\n\n"
            "fun main() {\n"
            "\tprint(describe(A.make()))\n"
            "\tprint(A.make().n)\n"
            "\tprint(B.name(B.Item(\"b\")))\n"
            "}\n"
        ),
        "A.gob": (
            "export (Item(..), make)\n\n"
            "type Item = Item { n : Int }\n\n"
            "fun make() -> Item = Item { n = 1 }\n"
        ),
        "B.gob": (
            "export (Item(..), name)\n\n"
            "type Item = Item(String)\n\n"
            "fun name(i : Item) -> String {\n\tlet Item(s) = i\n\ts\n}\n"
        ),
    },
    "Main.gob", True, True,
)


def environment(library: Path) -> dict[str, str]:
    # The suite names the library relative to the repository root, and these
    # run elsewhere.
    return dict(os.environ, TURKEY_LIB=str(library))


def write(root: Path, name: str, program) -> str:
    """Writes `program`'s modules under `root/name` and returns the path of its
    entry, relative to `root`."""
    files, entry, _, _ = program
    directory = root / name
    directory.mkdir()
    for file, text in files.items():
        if isinstance(text, bytes):
            (directory / file).write_bytes(text)
        else:
            (directory / file).write_text(text)
    return f"{name}/{entry}"


def checked_alone(root: Path, library: Path, entry: str, flags: tuple[str, ...] = ()) -> str:
    """What `turkey check` prints for `entry`, run in a process of its own,
    and its status, in `CompileCases.gob`'s shape."""
    result = subprocess.run(
        toolchain.command(bootc.binary(), "check", *flags, entry),
        cwd=root, env=environment(library), capture_output=True, text=True, timeout=120)
    assert result.stdout == ""
    return result.stderr + f"status {result.returncode}\n"


def stages(program) -> str:
    _, _, loaded, checked = program
    return f"loaded: {loaded}\nchecked: {checked}\n"


def compare(tmp_path: Path, library: Path, programs: dict, flags: tuple[str, ...] = ()) -> None:
    order = []
    expected = []
    clean = write(tmp_path, "clean", CLEAN)
    for name, program in programs.items():
        entry = write(tmp_path, name, program)
        for path, which in [(entry, program), (clean, CLEAN)]:
            order.append(path)
            expected.append(checked_alone(tmp_path, library, path, flags) + stages(which))
        # Every failing program did fail, so each comparison covers a stop.
        if not program[3]:
            assert not expected[-2].split("loaded:")[0].endswith("status 0\n"), name
    result = lang.run(DRIVER, args=(*flags, *order), cwd=tmp_path, env=environment(library))
    assert result.code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == "".join(expected)


def test_checks_in_one_process_match_separate_processes(tmp_path: Path) -> None:
    compare(tmp_path, REPO_ROOT / "lib", PROGRAMS)


def test_a_denied_finding_fails_the_check(tmp_path: Path) -> None:
    program = PROGRAMS["lint_finding"]
    compare(tmp_path, REPO_ROOT / "lib",
            {"lint_finding": (program[0], program[1], True, True)}, ("--deny-warnings",))


def test_a_library_module_that_imports_a_missing_one(tmp_path: Path) -> None:
    # The library's own imports are looked for in the library alone, so this
    # needs a library with a module of its own added.
    library = tmp_path / "lib"
    shutil.copytree(REPO_ROOT / "lib", library)
    (library / "Broken.gob").write_text("export (f)\n\nimport Nowhere.Else ()\n\nfun f() = 1\n")
    programs = {
        "library_edge": (
            {"Main.gob": "import Broken\n\nfun main() { print(Broken.f()) }\n"},
            "Main.gob", False, False),
    }
    root = tmp_path / "programs"
    root.mkdir()
    compare(root, library, programs)


def test_a_quiet_check_writes_nothing(tmp_path: Path) -> None:
    order = [write(tmp_path, name, program) for name, program in PROGRAMS.items()]
    order.append(write(tmp_path, "clean", CLEAN))
    result = lang.run(DRIVER, args=("--silent", *order), cwd=tmp_path,
                      env=environment(REPO_ROOT / "lib"))
    assert result.code == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""


def test_the_declaration_dump_stops_on_an_error(tmp_path: Path) -> None:
    # `--dump decls` registers the declarations on the command line's own
    # path, and stops there with the error and nothing dumped.
    (tmp_path / "Main.gob").write_text("type T = A(Option)\n\nfun main() { print(1) }\n")
    result = subprocess.run(
        toolchain.command(bootc.binary(), "check", "--dump", "decls", "Main.gob"),
        cwd=tmp_path, env=environment(REPO_ROOT / "lib"), capture_output=True, text=True,
        timeout=120)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == (
        "Main.gob:1:12: type error: 'Option' has kind * -> *, but a type of kind * is "
        "needed here\n")


def test_a_refusal_stops_before_the_next_module(tmp_path: Path) -> None:
    # `Main` imports `Refused`, so `Refused` is resolved and desugared first,
    # and its refusal stops the compile before `Main`'s own error is found.
    programs = {
        "refused_then_unresolved": (
            {"Main.gob": "import Refused\n\nfun main() { print(nowhere(Refused.f(Some(1)))) }\n",
             "Refused.gob": "export (f)\n\nfun f(o : Option Int) -> Option Int {\n"
                            "\tprint([return Some(o?)])\n\tSome(1)\n}\n"},
            "Main.gob", False, False),
    }
    compare(tmp_path, REPO_ROOT / "lib", programs)
    output = checked_alone(tmp_path, REPO_ROOT / "lib", "refused_then_unresolved/Main.gob")
    assert "unsupported" in output
    assert "nowhere" not in output


def test_the_cycle_is_reread_with_its_type_names(tmp_path: Path) -> None:
    # The error comes from the second read: the first takes `Foo(Int,)` for
    # a constructor, whose payload may end in a comma.
    entry = write(tmp_path, "cycle_reparse_error", PROGRAMS["cycle_reparse_error"])
    output = checked_alone(tmp_path, REPO_ROOT / "lib", entry)
    assert output.endswith(
        "Cyc.gob:5:18: parse error: a tuple cannot have just one component; remove the "
        "trailing ','\nstatus 1\n"), output
    assert output.count("\n") == 2, output
