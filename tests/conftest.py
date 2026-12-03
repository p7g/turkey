import hashlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

# One worker for every program the suite compiles and runs, the compiler
# included, unless a test asks for more: the suite already runs a process per
# core, and each spawning a worker per core as well would be that squared.
os.environ.setdefault("TURKEY_WORKERS", "1")
# The compiler checks its own name resolution, the spans and comments of
# every file it parses, that no two of its checks' fixes overlap, and every
# "not used" answer of the optimizer's occurrence table, on everything the
# suite compiles, the bootstrap included.
os.environ.setdefault("TURKEY_CHECK_BINDERS", "1")
os.environ.setdefault("TURKEY_CHECK_SPANS", "1")
os.environ.setdefault("TURKEY_CHECK_FIXES", "1")
os.environ.setdefault("TURKEY_CHECK_OCCURRENCES", "1")
# The compiler under test is cached under the temporary directory, where no
# `lib/` lies above it, so the suite names the library: `lib` relative to each
# process's working directory, which is the repository root unless a test
# says otherwise. It is assigned rather than defaulted, so a `TURKEY_LIB` in
# the developer's shell cannot point the suite at another checkout's library.
# A test of the lookup itself removes the variable.
os.environ["TURKEY_LIB"] = "lib"


@pytest.fixture
def probe_library(request: pytest.FixtureRequest,
                  monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A copy of `lib/` for this test alone, which `TURKEY_LIB` names while
    the test runs, made afresh and removed afterwards. It is for a test that
    adds a module only the library may hold: one written into `lib/` itself
    is seen by every test that reads the library's modules while it exists."""
    # The copy's path is in what `tests/lang.py` caches a compile under, and
    # in the diagnostics it caches, so it is the same on every run of the
    # test rather than under `tmp_path`, which would miss the cache each time.
    # The checkout is part of it, so two checkouts' suites do not share one.
    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256(f"{root}\0{request.node.nodeid}".encode()).hexdigest()[:16]
    home = Path(tempfile.gettempdir()) / "turkey-probe" / digest
    shutil.rmtree(home, ignore_errors=True)
    library = home / "lib"
    shutil.copytree(root / "lib", library)
    monkeypatch.setenv("TURKEY_LIB", str(library))
    yield library
    shutil.rmtree(home, ignore_errors=True)
