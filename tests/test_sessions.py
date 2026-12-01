"""`src/Turkey/Diag.gob` and `src/Turkey/Lint.gob`: what one compile's
`Diag.withSession` reports, prints and cleans up, and what its
`Lint.withRun` claims, holds and reports at which level, does not reach
another compile in the same process.

`src/SessionCases.gob` runs several sessions one after another, one nested in
another, one whose tasks run on workers, and lint runs with different levels,
and prints a line per fact it checks.
"""

from pathlib import Path

from tests import lang

REPO_ROOT = Path(__file__).resolve().parents[1]
DRIVER = REPO_ROOT / "src" / "SessionCases.gob"


def test_sessions_are_independent(tmp_path: Path) -> None:
    # Several workers, so that the tasks a session starts run on threads
    # other than the one that bound it.
    result = lang.run(
        DRIVER, args=(str(tmp_path),), cwd=REPO_ROOT, env={"TURKEY_WORKERS": "8"}
    )
    assert result.code == 0, result.stderr
    assert result.stdout.splitlines() == [
        "first session counts its error: True",
        "second session starts clean: True",
        "second session has no error after printing: True",
        "first session writes JSON: True",
        "second session writes text: True",
        "second session fails with 1 and no note: True",
        "inner session starts clean: True",
        "outer session keeps its count: True",
        "outer session still writes text: True",
        "first session is stopped: True",
        "next session is not stopped: True",
        "next session fails with its own status: True",
        "outer session is not stopped after an inner stop: True",
        "every worker sees its session: True",
        "first compile denies its warning: True",
        "second compile warns as a fresh one does: True",
        "outer compile warns after an inner one denies: True",
    ]
    # The second session prints its own warning and nothing the first
    # reported. A stopped session prints its stop and drops what follows,
    # and the session after it prints its own warning.
    assert result.stderr == (
        "second.gob: warning: second session's warning\n"
        "stopped.gob: parse error: first session's stop\n"
        "next.gob: warning: next session's warning\n"
        "inner.gob: parse error: inner session's stop\n"
    )
    # The last session's exit removes the file it named, and not the one an
    # earlier session named.
    assert (tmp_path / "earlier").exists()
    assert not (tmp_path / "last").exists()


def test_diag_outside_a_session_is_an_internal_error() -> None:
    result = lang.run(DRIVER, args=("outside",), cwd=REPO_ROOT)
    assert result.code == 1
    assert result.stdout == ""
    assert (
        "panic: internal error: Turkey.Diag used outside 'withSession'"
        in result.stderr
    )
