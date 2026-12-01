"""A program cut short or missing a token is reported as the user's error,
never as an internal error or a panic.

A parse error stops the compile and leaves error nodes in the declaration it
stopped in, and no stage after the parser may meet one. Each seed below holds
constructs whose parse has sites, or bookkeeping, of its own; every variant of
it with the text cut before a token, or with one token deleted, is checked
through `src/CompileCases.gob`, with the span and binder checks on.

A stage that meets an error node raises an internal error through
`Diag.fail`, which after a stop prints nothing more and exits with the stop's
status. So the exit status of the whole run is what catches an error node
that got through, and the "internal error" text only catches one met before
any stop. Keep both checks.

The variants are fixed by the seeds, so the test is deterministic. There is
one test per seed, whose variants are checked in one process, so the suite's
workers share them out.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from tests import lang

REPO_ROOT = Path(__file__).resolve().parents[1]
DRIVER = REPO_ROOT / "src" / "CompileCases.gob"

# Each seed checks clean, so its own entry has status 0 and every failure is a
# variant's.
SEEDS = {
    "let_else": (
        "fun head(xs : Array Int) -> Option Int = if len(xs) > 0 { Some(xs[0]) } else { None }\n\n"
        "fun first(xs : Array Int) -> Int {\n"
        "\tlet Some(x) = head(xs) else {\n"
        "\t\tprint(len(xs) + 1)\n"
        "\t\treturn 0\n"
        "\t}\n"
        "\tlet (a, b) = (x, x + 1)\n"
        "\ta + b\n"
        "}\n\n"
        "fun main() { print(first([1, 2])) }\n"
    ),
    "placeholders": (
        "fun main() {\n"
        "\tlet add = \\_ + 1\n"
        "\tlet both = \\(_, _ * 2)\n"
        "\tprint(Vec.map([1, 2], add(_)))\n"
        "\tprint(both(3))\n"
        "}\n"
    ),
    "holes": (
        "fun main() {\n"
        "\tlet n = 3\n"
        "\tprint(\"n is ${n}, twice ${n * 2}, ${if n > 2 { \"big\" } else { \"small\" }}\")\n"
        "}\n"
    ),
    "match_arms": (
        "type Shape = Circle(Int) | Dot(Int) | Rect { w : Int, h : Int }\n"
        "\n"
        "fun area(s : Shape) -> Int = match s {\n"
        "\tCircle(r) | Dot(r) -> 3 * r * r\n"
        "\tRect { w, h = 0 }  -> w\n"
        "\tRect { w, h }      -> {\n"
        "\t\tlet a = w * h\n"
        "\t\ta\n"
        "\t}\n"
        "}\n"
        "\n"
        "fun main() { print(area(Rect { w = 2, h = 3 })) }\n"
    ),
    "if_let_and_while_let": (
        "fun main() {\n"
        "\tvar o = Some(3)\n"
        "\tif let Some(n) = o, n > 1, let m = n * 2 {\n"
        "\t\tprint(m)\n"
        "\t} else if let None = o {\n"
        "\t\tprint(0)\n"
        "\t}\n"
        "\twhile let Some(n) = o, n > 0 {\n"
        "\t\to = if n > 1 { Some(n - 1) } else { None }\n"
        "\t}\n"
        "}\n"
    ),
    "modules": (
        "export (Shape(..), area, (<+>), main)\n"
        "\n"
        "import Data.Set as Set\n"
        "import Data.Option (unwrapOr)\n"
        "\n"
        "type Shape = Circle(Int) | Square((Int, Int))\n"
        "\n"
        "fun area(s : Shape) -> Int = match s {\n"
        "\tCircle(r)      -> 3 * r * r\n"
        "\tSquare((w, h)) -> w * h\n"
        "}\n"
        "\n"
        "fun plus(a : (Int), b : Int) -> Int = a + b\n"
        "\n"
        "infix Combine (<+>) = plus\n"
        "\n"
        "fun main() {\n"
        "\tlet ((x)) = unwrapOr(Some(1), 0)\n"
        "\tlet seen = Set.new()\n"
        "\tSet.add(seen, area(Circle(x)) <+> 2)\n"
        "\tprint(Set.contains(seen, 5))\n"
        "}\n"
    ),
    "classes": (
        "type Shape : Eq, Ord = Circle(Int) | Square((Int, Int))\n"
        "\n"
        "class Named t {\n"
        "\tfun name(t) -> String\n"
        "}\n"
        "\n"
        "instance Named Shape {\n"
        "\tfun name(s) = match s {\n"
        "\t\tCircle(_)        -> \"circle\"\n"
        "\t\tSquare(((w, _))) -> \"square ${w}\"\n"
        "\t}\n"
        "}\n"
        "\n"
        "fun main() {\n"
        "\tprint(name(Square((2, 3))))\n"
        "\tprint(Circle(1) == Circle(1))\n"
        "}\n"
    ),
}

# A seed for what a program outside the standard library cannot declare, so
# its own entry fails with only this error; its variants still exercise the
# parser.
FOREIGN = (
    "foreign",
    (
        "foreign \"c\" 6 {\n"
        "\t\"abs\" fun cAbs(n : Int) -> Int\n"
        "\t\"printf\" fun printf(format : Prim.Ptr, ... value : Int) -> Int\n"
        "}\n"
        "\n"
        "foreign \"labs\" fun cLabs(n : Int, ... rest : Int) -> Int\n"
        "\n"
        "fun main() { print(cAbs(-1)) }\n"
    ),
    "a 'foreign' function without a body can appear only in",
)

# A newline, a multi-character operator, a word, or any other single character
# that is not a space. Holes and string literals are cut inside too, which is
# where their own sites are, and deleting a newline joins two lines.
TOKEN = re.compile(r"\n|->|==|!=|<=|>=|&&|\|\||\$\{|\w+|\S")


def variants(text: str) -> list[str]:
    """Returns `text` cut before each token, then `text` with each token
    deleted, in that order, each variant once."""
    spans = [m.span() for m in TOKEN.finditer(text)]
    cut = [text[:start] for start, _ in spans]
    deleted = [text[:start] + text[end:] for start, end in spans]
    # Keep the first of each, so the order does not depend on hashing.
    # Putting a newline before each token too would more than triple the
    # test's time: most such variants parse, and are then checked in full.
    return list(dict.fromkeys(cut + deleted))


# One check's output from `src/CompileCases.gob`: its diagnostics, then its
# status and the stages that finished.
CHECK = re.compile(r"(.*?)status (\d+)\nloaded: \w+\nchecked: \w+\n", re.S)


# Every seed, with what its own entry's check must come to: `None` for a
# clean check, or a text every line of its diagnostics holds.
CASES = {**{name: (seed, None) for name, seed in SEEDS.items()},
         FOREIGN[0]: (FOREIGN[1], FOREIGN[2])}


# One test per seed, so that the suite's workers share the checks out.
@pytest.mark.parametrize("name", CASES)
def test_broken_input_never_reaches_an_internal_error(tmp_path: Path, name: str) -> None:
    seed, error = CASES[name]
    entries = []
    for i, text in enumerate([seed, *variants(seed)]):
        directory = tmp_path / f"{name}_{i}"
        directory.mkdir()
        (directory / "Main.gob").write_text(text)
        entries.append(f"{directory.name}/Main.gob")
    environment = dict(os.environ, TURKEY_LIB=str(REPO_ROOT / "lib"),
                       TURKEY_CHECK_SPANS="1", TURKEY_CHECK_BINDERS="1")
    result = lang.run(DRIVER, args=tuple(entries), cwd=tmp_path, env=environment)
    output = result.stdout + result.stderr
    # A check that ends the process prints nothing after its stop, so name
    # the entry it reached: the first with no check in the output.
    assert result.code == 0, (
        entries[min(len(CHECK.findall(result.stdout)), len(entries) - 1)], output[-4000:])
    assert "internal error" not in output, output
    checks = CHECK.findall(result.stdout)
    assert "".join(f"{d}status {s}\n" for d, s in checks) == re.sub(
        r"loaded: \w+\nchecked: \w+\n", "", result.stdout)
    assert len(checks) == len(entries)
    diagnostics, status = checks[0]
    if error is None:
        assert status == "0", diagnostics
    else:
        assert status == "1", diagnostics
        assert all(error in line for line in diagnostics.splitlines()), diagnostics
