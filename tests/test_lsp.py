"""`turkey lsp`, the language server in `src/Turkey/LSP/`.

Each test starts the real server and talks to it over its standard input and
output, as an editor does: it writes framed JSON-RPC messages and reads what
comes back. Everything the server writes to its standard output must be a
framed message, so a stray byte there fails the read.

A test says every message the server writes, in order: `request` and
`diagnostics` take the next message and fail if it is any other, and a
session ends with nothing left unread. So a response nobody asked for, or a
publish too many, fails the test that provoked it.

The server waits for a pause in the messages before it checks a document, so
a test does not sleep: it reads the message it expects, and the read gives up
after `PATIENCE` seconds. Nor may a test lean on two of its writes arriving
within that pause: messages that must be read together are written
`together`, and `TURKEY_LSP_TEST_GAP=0.3` runs every test with that many
seconds after each write, which is how to find one that does.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from tests import bootc, toolchain

ROOT = bootc.REPO_ROOT
PATIENCE = 120
GAP = float(os.environ.get("TURKEY_LSP_TEST_GAP", "0"))

TYPE_ERROR = 'fun main() {\n\tlet n : Int = "one"\n\tprint(n)\n}\n'
FIXED = "fun main() {\n\tlet n : Int = 1\n\tprint(n)\n}\n"


class Server:
    """One `turkey lsp` process and the messages it has written.

    `errors` is everything the server wrote to its standard error, and is
    empty until `wait` returns."""

    def __init__(self, cwd: Path = ROOT, **variables: str) -> None:
        self.process = subprocess.Popen(
            toolchain.command(bootc.binary(), "lsp"), cwd=cwd,
            env=dict(os.environ, **variables),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.messages: queue.Queue[Any] = queue.Queue()
        self.next_id = 0
        self.errors = b""
        self.held: list[bytes] | None = None
        threading.Thread(target=self._read, daemon=True).start()
        self.errors_reader = threading.Thread(target=self._read_errors, daemon=True)
        self.errors_reader.start()

    def _read(self) -> None:
        out = self.process.stdout
        assert out is not None
        while True:
            length = None
            while True:
                line = out.readline()
                if line == b"":
                    self.messages.put(EOFError())
                    return
                if line == b"\r\n":
                    break
                name, _, value = line.decode("ascii").partition(":")
                if name != "Content-Length":
                    self.messages.put(AssertionError(f"not a header: {line!r}"))
                    return
                length = int(value)
            if length is None:
                self.messages.put(AssertionError("a message with no Content-Length"))
                return
            self.messages.put(json.loads(out.read(length).decode("utf-8")))

    def _read_errors(self) -> None:
        err = self.process.stderr
        assert err is not None
        self.errors = err.read()

    def write(self, data: bytes) -> None:
        if self.held is not None:
            self.held.append(data)
            return
        assert self.process.stdin is not None
        self.process.stdin.write(data)
        self.process.stdin.flush()
        time.sleep(GAP)

    @contextmanager
    def together(self):
        """Everything written inside is written at once when it ends, so the
        server reads it all before it checks anything."""
        self.held = []
        try:
            yield
        finally:
            data, self.held = b"".join(self.held), None
        self.write(data)

    def send(self, message: dict[str, Any]) -> None:
        self.write(frame(message))

    def notify(self, method: str, params: Any = None) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def receive(self) -> Any:
        message = self.messages.get(timeout=PATIENCE)
        if isinstance(message, Exception):
            raise message
        return message

    def request(self, method: str, params: Any = None, id: Any = None) -> Any:
        """Sends a request and returns its response, whole, which must be the
        next message."""
        if id is None:
            self.next_id += 1
            id = self.next_id
        self.send({"jsonrpc": "2.0", "id": id, "method": method, "params": params})
        message = self.receive()
        assert message.get("id") == id and "method" not in message, message
        return message

    def initialize(self, encodings: list[str] | None = None, folder: Path | None = None,
                   options: Any = None, links: bool = False, watching: bool = False) -> Any:
        """Initializes the server as a client that watches files for a
        server that registers for it, if `watching`, and then reads and
        answers the registration, which must be the next message."""
        general = {} if encodings is None else {"positionEncodings": encodings}
        result = self.request("initialize", {
            "processId": None,
            "rootUri": None if folder is None else folder.as_uri(),
            "capabilities": {
                "general": general,
                "textDocument": {"definition": {"linkSupport": links}},
                "workspace": {"didChangeWatchedFiles": {"dynamicRegistration": watching}},
            },
            "initializationOptions": options,
        })["result"]
        self.notify("initialized", {})
        if watching:
            asked = self.receive()
            assert asked["method"] == "client/registerCapability", asked
            assert asked["params"] == {"registrations": [{
                "id": "watched-files", "method": "workspace/didChangeWatchedFiles",
                "registerOptions": {"watchers": [
                    {"globPattern": "**/*.gob"},
                    # Created and deleted, for the directories among them.
                    {"globPattern": "**/*", "kind": 1 + 4}]}}]}
            self.send({"jsonrpc": "2.0", "id": asked["id"], "result": None})
        return result

    def watched(self, *changes: tuple[Path, int]) -> None:
        """Says that each file changed on disk: its type is 1 for a file
        that appeared, 2 for one that changed and 3 for one that went."""
        self.notify("workspace/didChangeWatchedFiles", {"changes": [
            {"uri": path.as_uri(), "type": kind} for path, kind in changes]})

    def open(self, uri: str, text: str, version: int = 1) -> None:
        self.notify("textDocument/didOpen", {"textDocument": {
            "uri": uri, "languageId": "turkey", "version": version, "text": text}})

    def change(self, uri: str, text: str, version: int) -> None:
        self.notify("textDocument/didChange", {
            "textDocument": {"uri": uri, "version": version},
            "contentChanges": [{"text": text}]})

    def diagnostics(self, uri: str) -> Any:
        """The parameters of the next message, which must be a
        `publishDiagnostics` for `uri`."""
        message = self.receive()
        assert message.get("method") == "textDocument/publishDiagnostics", message
        assert message["params"]["uri"] == uri, message
        return message["params"]

    def definition(self, uri: str, at: dict[str, int]) -> Any:
        """The answer to a `textDocument/definition` at the position `at` of
        `uri`, which must be the next message."""
        return self.request("textDocument/definition", {
            "textDocument": {"uri": uri}, "position": at})["result"]

    def finish(self) -> int:
        """Shuts the server down and returns its exit status."""
        assert self.request("shutdown")["result"] is None
        self.notify("exit")
        return self.wait()

    def wait(self) -> int:
        """Returns the exit status of the server, which must write nothing
        more. `errors` is whole once this returns."""
        status = self.process.wait(timeout=PATIENCE)
        with pytest.raises(EOFError):
            unread = self.receive()
            raise AssertionError(f"an unexpected message: {unread}")
        # Wait for the thread that reads the standard error, because the
        # server's exit does not mean that thread has run: `errors` is
        # assigned only once its read has reached the end of the pipe.
        self.errors_reader.join(timeout=PATIENCE)
        assert not self.errors_reader.is_alive(), "the standard error was never closed"
        return status


def frame(message: Any) -> bytes:
    body = json.dumps(message).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


@pytest.fixture
def server():
    """A server that the test leaves either ended or with nothing unread, in
    which case it is shut down here."""
    started = Server()
    try:
        yield started
        if started.process.poll() is None:
            assert started.finish() == 0
    finally:
        started.process.kill()


def position(line: int, character: int) -> dict[str, int]:
    return {"line": line, "character": character}


def test_initialize_answers_the_capabilities(server: Server) -> None:
    result = server.initialize()
    assert result == {
        "capabilities": {
            "positionEncoding": "utf-16",
            "textDocumentSync": {"openClose": True, "change": 1, "save": {"includeText": False}},
            "documentFormattingProvider": True,
            "definitionProvider": True,
        },
        "serverInfo": {"name": "turkey"},
    }
    assert server.finish() == 0
    assert server.errors == b""


@pytest.mark.parametrize("offered, chosen", [
    (["utf-8", "utf-32", "utf-16"], "utf-32"),
    (["utf-16"], "utf-16"),
    (["utf-8"], "utf-16"),
    ([], "utf-16"),
])
def test_the_position_encoding_is_utf32_only_when_the_client_lists_it(
        server: Server, offered: list[str], chosen: str) -> None:
    assert server.initialize(offered)["capabilities"]["positionEncoding"] == chosen


def test_the_lifecycle_follows_the_specification(server: Server) -> None:
    server.open("untitled:Early", TYPE_ERROR)
    early = server.request("textDocument/formatting", {"textDocument": {"uri": "untitled:Early"}})
    assert early["error"]["code"] == -32002
    server.initialize()
    assert server.request("initialize", {"capabilities": {}})["error"]["code"] == -32600
    assert server.request("textDocument/hover", {})["error"]["code"] == -32601
    assert server.request("$/unknown")["error"]["code"] == -32601
    server.notify("$/cancelRequest", {"id": 99})
    server.notify("workspace/didChangeConfiguration", {"settings": {}})
    assert server.request("shutdown")["result"] is None
    assert server.request("textDocument/formatting", {})["error"]["code"] == -32600
    server.notify("exit")
    assert server.wait() == 0
    assert server.errors == b""


def test_exit_without_shutdown_is_status_1(server: Server) -> None:
    server.initialize()
    server.notify("exit")
    assert server.wait() == 1


def test_exit_before_initialize_is_status_1(server: Server) -> None:
    server.notify("exit")
    assert server.wait() == 1


def test_the_end_of_the_input_ends_the_server(server: Server) -> None:
    server.initialize()
    assert server.process.stdin is not None
    server.process.stdin.close()
    assert server.wait() == 1


def test_a_type_error_is_published_and_cleared_when_fixed(server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, TYPE_ERROR)
    published = server.diagnostics(uri)
    assert published["version"] == 1
    [diagnostic] = published["diagnostics"]
    assert diagnostic["severity"] == 1
    assert diagnostic["source"] == "turkey"
    assert diagnostic["message"] == "expected 'String', found 'Int' in the annotation on 'n'"
    assert diagnostic["range"] == {"start": position(1, 5), "end": position(1, 12)}
    server.change(uri, FIXED, 2)
    assert server.diagnostics(uri) == {"uri": uri, "version": 2, "diagnostics": []}
    assert server.finish() == 0
    assert server.errors == b""


def test_a_syntax_error_is_published(server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, "fun main() {\n\tlet = 1\n}\n")
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert diagnostic["severity"] == 1
    assert diagnostic["range"]["start"] == position(1, 5)


def test_two_checks_in_a_row_report_different_errors(server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, TYPE_ERROR)
    [first] = server.diagnostics(uri)["diagnostics"]
    server.change(uri, "fun main() {\n\tprint(1)\n\tprint(missing)\n}\n", 2)
    published = server.diagnostics(uri)
    [second] = published["diagnostics"]
    assert published["version"] == 2
    assert second["range"]["start"] == position(2, 7)
    assert "missing" in second["message"]
    assert second["message"] != first["message"]


def test_a_lint_finding_is_a_warning_with_its_check_as_the_code(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, "import Data.Set as Set\n\nfun main() {\n\tprint(1)\n}\n")
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert diagnostic["severity"] == 2
    assert diagnostic["code"] == "unused-import"
    assert diagnostic["range"]["start"] == position(0, 0)


def test_an_untitled_document_is_checked_and_formatted(server: Server) -> None:
    server.initialize()
    uri = "untitled:Untitled-1"
    text = 'import Data.Set as Set\n\nfun main() {\n\tlet s : Set.Set Int = "no"\n\tprint(Set.contains(s, 1))\n}\n'
    server.open(uri, text)
    published = server.diagnostics(uri)
    [diagnostic] = published["diagnostics"]
    assert published["uri"] == uri
    assert diagnostic["range"]["start"] == position(3, 5)
    messy = "import Data.Set as Set\nfun main() { print(1) ; print(Set.contains(Set.new(), 1)) }\n"
    server.change(uri, messy, 2)
    assert server.diagnostics(uri)["diagnostics"] == []
    [edit] = server.request("textDocument/formatting", {
        "textDocument": {"uri": uri}, "options": {"tabSize": 4, "insertSpaces": False}})["result"]
    assert edit["range"] == {"start": position(0, 0), "end": position(2, 0)}
    assert edit["newText"] == format_stdin(messy)


def test_an_untitled_document_imports_from_the_workspace_folder(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "Helper.gob").write_text("export (twice)\n\nfun twice(n : Int) -> Int = n * 2\n")
    server = Server()
    try:
        server.initialize(folder=folder)
        uri = "untitled:Untitled-1"
        server.open(uri, 'import Helper (twice)\n\nfun main() {\n\tprint(twice("two"))\n}\n')
        [diagnostic] = server.diagnostics(uri)["diagnostics"]
        assert diagnostic["range"]["start"]["line"] == 3
        assert "String" in diagnostic["message"]
    finally:
        server.process.kill()


ASTRAL = 'fun main() {\n\tlet s = "\U0001F983\U0001F983"; let n : Int = "one"\n\tprint(s)\n\tprint(n)\n}\n'


@pytest.mark.parametrize("encoding, start, end", [("utf-16", 21, 28), ("utf-32", 19, 26)])
def test_a_column_after_an_astral_character_is_in_the_agreed_encoding(
        server: Server, tmp_path: Path, encoding: str, start: int, end: int) -> None:
    server.initialize([encoding])
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, ASTRAL)
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert diagnostic["range"] == {"start": position(1, start), "end": position(1, end)}


@pytest.mark.parametrize("encoding, character", [("utf-16", 34), ("utf-32", 33)])
def test_a_formatting_edit_ends_in_the_agreed_encoding(
        server: Server, encoding: str, character: int) -> None:
    server.initialize([encoding])
    uri = "untitled:Untitled-1"
    text = 'fun main() { print(1) ; print("\U0001F983") }\n-- \U0001F983 the last line has no newline'
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    [edit] = server.request("textDocument/formatting", {"textDocument": {"uri": uri}})["result"]
    assert edit["range"] == {"start": position(0, 0), "end": position(1, character)}
    assert edit["newText"] == format_stdin(text)


def test_formatting_a_formatted_document_makes_no_edit(server: Server) -> None:
    server.initialize()
    server.open("untitled:Untitled-1", FIXED)
    assert server.diagnostics("untitled:Untitled-1")["diagnostics"] == []
    result = server.request("textDocument/formatting", {"textDocument": {"uri": "untitled:Untitled-1"}})
    assert result["result"] == []


def test_formatting_a_document_that_does_not_parse_makes_no_edit(server: Server) -> None:
    server.initialize()
    uri = "untitled:Untitled-1"
    server.open(uri, "fun main( {\n")
    assert len(server.diagnostics(uri)["diagnostics"]) == 1
    assert server.request("textDocument/formatting", {"textDocument": {"uri": uri}})["result"] == []
    # A document that did not parse leaves nothing behind for the next request.
    server.change(uri, "fun main() { print(1) ; print(2) }\n", 2)
    assert server.diagnostics(uri)["diagnostics"] == []
    [edit] = server.request("textDocument/formatting", {"textDocument": {"uri": uri}})["result"]
    assert edit["newText"] == "fun main() {\n\tprint(1)\n\tprint(2)\n}\n"


def test_formatting_a_document_that_is_not_open_is_an_error(server: Server) -> None:
    server.initialize()
    response = server.request("textDocument/formatting", {"textDocument": {"uri": "untitled:None"}})
    assert response["error"]["code"] == -32602
    assert server.request("textDocument/formatting", [1, 2])["error"]["code"] == -32602


def format_stdin(text: str) -> str:
    result = subprocess.run(toolchain.command(bootc.binary(), "format", "-"), cwd=ROOT,
                            input=text.encode("utf-8"), capture_output=True, timeout=600)
    assert result.returncode == 0, result.stderr
    return result.stdout.decode("utf-8")


def test_a_diagnostic_in_a_file_that_is_not_open_is_published_under_its_uri(
        server: Server, tmp_path: Path) -> None:
    helper = tmp_path / "Helper.gob"
    helper.write_text('export (twice)\n\nfun twice(n : Int) -> Int = n + "2"\n')
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    text = "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n"
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    published = server.diagnostics(helper.as_uri())
    assert "version" not in published
    [diagnostic] = published["diagnostics"]
    assert diagnostic["range"] == {"start": position(2, 30), "end": position(2, 31)}
    # Opening the file and fixing it there clears what was published for it,
    # though the file on disk is as broken as before.
    server.open(helper.as_uri(), "export (twice)\n\nfun twice(n : Int) -> Int = n + 2\n")
    assert server.diagnostics(helper.as_uri())["diagnostics"] == []


def test_a_check_that_stops_keeps_what_is_known_of_the_files_it_did_not_reach(
        server: Server, tmp_path: Path) -> None:
    helper = tmp_path / "Helper.gob"
    helper.write_text('export (twice)\n\nfun twice(n : Int) -> Int = n + "2"\n')
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n")
    assert server.diagnostics(uri)["diagnostics"] == []
    assert len(server.diagnostics(helper.as_uri())["diagnostics"]) == 1
    # The entry no longer parses, so its check never reads `Helper`.
    server.change(uri, "import Helper (twice)\n\nfun main( {\n", 2)
    message = server.receive()
    assert message["params"]["uri"] == uri and len(message["params"]["diagnostics"]) == 1
    # The next thing said about `Helper` is that it is clear, once nothing
    # open reads it: its error stood until then.
    server.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
    assert server.receive()["params"] == {"uri": uri, "diagnostics": []}
    assert server.receive()["params"] == {"uri": helper.as_uri(), "diagnostics": []}


CHAIN = {
    "A": "import B (b)\n\nfun main() {\n\tprint(b())\n}\n",
    "B": "export (b)\n\nimport C (c)\n\nfun b() -> String = c()\n",
    "C": "export (c)\n\nfun c() -> Int = 1\n",
}
C_FIXED = 'export (c)\n\nfun c() -> String = "s"\n'
A_BROKEN = "import B (b)\n\nfun main( {\n"


@pytest.mark.parametrize("apart", [False, True], ids=["together", "apart"])
def test_an_error_a_change_elsewhere_fixes_is_cleared_though_an_importer_stops(
        server: Server, tmp_path: Path, apart: bool) -> None:
    """`A` imports `B` imports `C`, all open. `B` is wrong only because of
    `C`. Fixing `C` while `A` stops parsing clears `B`: `B`'s own check
    says so, and `A`'s, which never reached `B`, has no say."""
    uris = {name: (tmp_path / f"{name}.gob").as_uri() for name in CHAIN}
    for name, text in CHAIN.items():
        (tmp_path / f"{name}.gob").write_text(text)
    server.initialize()
    with server.together():
        for name in "ABC":
            server.open(uris[name], CHAIN[name])
    assert server.diagnostics(uris["C"])["diagnostics"] == []
    [wrong] = server.diagnostics(uris["B"])["diagnostics"]
    assert "String" in wrong["message"]
    assert server.diagnostics(uris["A"])["diagnostics"] == []
    if apart:
        server.change(uris["A"], A_BROKEN, 2)
        assert len(server.diagnostics(uris["A"])["diagnostics"]) == 1
        server.change(uris["C"], C_FIXED, 2)
    else:
        with server.together():
            server.change(uris["C"], C_FIXED, 2)
            server.change(uris["A"], A_BROKEN, 2)
        assert len(server.diagnostics(uris["A"])["diagnostics"]) == 1
    assert server.diagnostics(uris["B"]) == {"uri": uris["B"], "version": 1, "diagnostics": []}
    server.change(uris["A"], CHAIN["A"], 3)
    assert server.diagnostics(uris["A"]) == {"uri": uris["A"], "version": 3, "diagnostics": []}


def test_an_error_in_a_file_on_disk_does_not_outlive_what_it_depended_on(
        server: Server, tmp_path: Path) -> None:
    """The same chain with `B` not open. Only `A`'s check reads `B`, and once
    `C` has changed and `A` stops before reaching `B`, nothing is known of
    `B`: its error is cleared, not kept on the word of a check that read
    another `C`."""
    uris = {name: (tmp_path / f"{name}.gob").as_uri() for name in CHAIN}
    for name, text in CHAIN.items():
        (tmp_path / f"{name}.gob").write_text(text)
    server.initialize()
    server.open(uris["C"], CHAIN["C"])
    assert server.diagnostics(uris["C"])["diagnostics"] == []
    server.open(uris["A"], CHAIN["A"])
    assert server.diagnostics(uris["A"])["diagnostics"] == []
    assert len(server.diagnostics(uris["B"])["diagnostics"]) == 1
    # `A` alone stops parsing: `B` does not import `A`, so what is known of
    # `B` stands, and nothing is said about it.
    server.change(uris["A"], A_BROKEN, 2)
    assert len(server.diagnostics(uris["A"])["diagnostics"]) == 1
    # `C` changes while `A` still does not parse.
    server.change(uris["C"], C_FIXED, 2)
    assert server.diagnostics(uris["B"]) == {"uri": uris["B"], "diagnostics": []}
    # `A` parses again, reads `B`, and finds it clean: nothing more is said.
    server.change(uris["A"], CHAIN["A"], 3)
    assert server.diagnostics(uris["A"]) == {"uri": uris["A"], "version": 3, "diagnostics": []}
    # And wrong again, which only `A`'s check can find.
    server.change(uris["C"], CHAIN["C"], 3)
    assert len(server.diagnostics(uris["B"])["diagnostics"]) == 1


def test_a_check_that_finishes_clears_a_file_another_document_found_wrong(
        server: Server, tmp_path: Path) -> None:
    helper = tmp_path / "Helper.gob"
    helper.write_text('export (twice)\n\nfun twice(n : Int) -> Int = n + "2"\n')
    server.initialize()
    one = (tmp_path / "one.gob").as_uri()
    two = (tmp_path / "two.gob").as_uri()
    text = "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n"
    server.open(one, text)
    assert server.diagnostics(one)["diagnostics"] == []
    assert len(server.diagnostics(helper.as_uri())["diagnostics"]) == 1
    # The file is fixed on disk, and the next check to read it is another
    # document's.
    helper.write_text("export (twice)\n\nfun twice(n : Int) -> Int = n * 2\n")
    server.open(two, text)
    assert server.diagnostics(helper.as_uri()) == {"uri": helper.as_uri(), "diagnostics": []}
    assert server.diagnostics(two)["diagnostics"] == []


IMPORTER = "import B (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n"


def two_importers_of_a_broken_file(server: Server, tmp_path: Path) -> tuple[str, str, str]:
    """Opens `X.gob` and `A.gob`, which both import a `B.gob` on disk with a
    type error, and an unrelated `C.gob`, and returns the URIs of `A`, `X`
    and `B`. The check of `A` is the most recent to have read `B`."""
    broken = tmp_path / "B.gob"
    broken.write_text('export (twice)\n\nfun twice(n : Int) -> Int = n + "2"\n')
    a, x, c = ((tmp_path / f"{stem}.gob").as_uri() for stem in "AXC")
    server.initialize()
    server.open(c, FIXED)
    assert server.diagnostics(c)["diagnostics"] == []
    server.open(x, IMPORTER)
    assert server.diagnostics(x)["diagnostics"] == []
    assert len(server.diagnostics(broken.as_uri())["diagnostics"]) == 1
    # A document that opens is checked first and the others after it, and
    # none of those checks changes what is published for `B`.
    server.open(a, IMPORTER)
    assert server.diagnostics(a)["diagnostics"] == []
    # A change to `A` alone has only `A` checked, after every check above.
    server.change(a, IMPORTER + "\n", 2)
    settled(server, a)
    return a, x, broken.as_uri()


def settled(server: Server, uri: str) -> None:
    """Asks a request about `uri`, which has it checked if it waits to be,
    and fails if anything is published before the answer."""
    server.definition(uri, position(0, 0))


def test_a_file_stays_as_another_document_found_it_when_one_stops_importing_it(
        server: Server, tmp_path: Path) -> None:
    a, x, broken = two_importers_of_a_broken_file(server, tmp_path)
    # `A` no longer reads `B`, and its check finishes. The latest check of
    # `X` still found `B` broken, so nothing is published for `B`.
    server.change(a, "fun main() {}\n", 3)
    settled(server, a)
    # When `X` stops reading it too, no check holds anything in it.
    server.change(x, "fun main() {}\n", 2)
    assert server.diagnostics(broken)["diagnostics"] == []


def test_a_file_stays_as_another_document_found_it_when_one_closes(
        server: Server, tmp_path: Path) -> None:
    a, x, broken = two_importers_of_a_broken_file(server, tmp_path)
    # Closing `A` drops what its check found in `B`, which the latest check
    # of `X` found too: `B` is not published as clear and then as broken.
    server.notify("textDocument/didClose", {"textDocument": {"uri": a}})
    settled(server, x)
    server.notify("textDocument/didClose", {"textDocument": {"uri": x}})
    assert server.diagnostics(broken)["diagnostics"] == []


def test_closing_a_document_clears_its_diagnostics(server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, TYPE_ERROR)
    assert len(server.diagnostics(uri)["diagnostics"]) == 1
    server.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
    assert server.diagnostics(uri) == {"uri": uri, "diagnostics": []}


def test_a_change_to_an_imported_document_rechecks_the_document_that_imports_it(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    main = (tmp_path / "main.gob").as_uri()
    helper = (tmp_path / "Helper.gob").as_uri()
    server.open(helper, "export (twice)\n\nfun twice(n : Int) -> Int = n * 2\n")
    assert server.diagnostics(helper)["diagnostics"] == []
    server.open(main, "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n")
    assert server.diagnostics(main)["diagnostics"] == []
    server.change(helper, "export (twice)\n\nfun twice(n : String) -> String = n + n\n", 2)
    [diagnostic] = server.diagnostics(main)["diagnostics"]
    assert diagnostic["range"]["start"] == position(3, 13)
    server.notify("textDocument/didSave", {"textDocument": {"uri": helper}})
    server.change(helper, "export (twice)\n\nfun twice(n : Int) -> Int = n * 2\n", 3)
    assert server.diagnostics(main)["diagnostics"] == []


def test_a_file_under_a_source_root_imports_by_full_names(tmp_path: Path) -> None:
    (tmp_path / "src" / "App").mkdir(parents=True)
    (tmp_path / "src" / "App" / "Helper.gob").write_text(
        "export (twice)\n\nfun twice(n : Int) -> Int = n * 2\n")
    text = 'export (four)\n\nimport App.Helper (twice)\n\nfun four() -> Int = twice("2")\n'
    uri = (tmp_path / "src" / "App" / "Tool.gob").as_uri()
    server = Server()
    try:
        server.initialize(folder=tmp_path, options={"sourceRoots": ["src"]})
        server.open(uri, text)
        [diagnostic] = server.diagnostics(uri)["diagnostics"]
        assert diagnostic["range"]["start"]["line"] == 4
        assert "String" in diagnostic["message"]
    finally:
        server.process.kill()
    # Without the root, the file's own directory is where its imports are
    # looked for, as `turkey check` looks for them.
    server = Server()
    try:
        server.initialize(folder=tmp_path)
        server.open(uri, text)
        [diagnostic] = server.diagnostics(uri)["diagnostics"]
        assert "App.Helper" in diagnostic["message"]
    finally:
        server.process.kill()


def test_a_library_file_is_checked_as_the_library_module_it_is(server: Server) -> None:
    server.initialize()
    # The Prelude, which every module imports, and a module that imports what
    # only the library may.
    for file in [ROOT / "lib" / "Prelude.gob", ROOT / "lib" / "JSON.gob"]:
        server.open(file.as_uri(), file.read_text(encoding="utf-8"))
        assert server.diagnostics(file.as_uri())["diagnostics"] == []


def test_a_programs_own_prelude_is_checked_as_its_prelude(server: Server, tmp_path: Path) -> None:
    server.initialize()
    prelude = (tmp_path / "Prelude.gob").as_uri()
    main = (tmp_path / "Main.gob").as_uri()
    text = ("export (.., module Turkey (..))\n\nimport Turkey\nimport Turkey (..)\n\n"
            "fun helper() -> Int = 1\n")
    # Alone, and with no file on disk.
    server.open(prelude, text)
    assert server.diagnostics(prelude)["diagnostics"] == []
    # Beside a document that uses it, which reads it as its Prelude.
    server.open(main, "fun main() {\n\tprint(helper())\n}\n")
    assert server.diagnostics(main)["diagnostics"] == []
    assert server.definition(main, inside("fun main() {\n\tprint(helper())\n}\n", "helper")) == {
        "uri": prelude, "range": name(text, "helper")}
    # It has no implicit Prelude of its own.
    server.change(prelude, "export (..)\n\nfun helper() -> Int = 1\n", 2)
    [diagnostic] = server.diagnostics(prelude)["diagnostics"]
    assert diagnostic["message"] == "unknown type 'Int'"


def test_changes_that_arrive_together_are_checked_once(server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    opened = {"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {
        "uri": uri, "languageId": "turkey", "version": 1, "text": TYPE_ERROR}}}
    changes = [{"jsonrpc": "2.0", "method": "textDocument/didChange", "params": {
        "textDocument": {"uri": uri, "version": version},
        "contentChanges": [{"text": TYPE_ERROR}, {"text": text}]}}
        for version, text in [(2, TYPE_ERROR), (3, "fun main( {\n"), (4, FIXED)]]
    server.write(b"".join(frame(message) for message in [opened, *changes]))
    assert server.diagnostics(uri) == {"uri": uri, "version": 4, "diagnostics": []}
    assert server.finish() == 0


def refused(server: Server) -> int:
    """The code of the next message, which must be an error with no id."""
    message = server.receive()
    assert message["id"] is None and "result" not in message, message
    return message["error"]["code"]


PING = {"jsonrpc": "2.0", "id": "ping", "method": "nope"}


@pytest.mark.parametrize("bad, said", [
    # Content that is not JSON, or not UTF-8.
    (b'Content-Length: 9\r\n\r\n{"a": 1,,', "not JSON"),
    (b"Content-Length: 2\r\n\r\n\xff\xfe", "not UTF-8"),
    # A header that is wrong, but says how long its content is. The first
    # thing wrong with it is the one named, and what is quoted is short.
    (b"Content-Length: 4\r\nGarbage\r\n\r\nnull", "the header line 'Garbage' has no ':'"),
    (b"Garbage\r\nContent-Length: 4\r\n\r\nnull", "the header line 'Garbage' has no ':'"),
    (b"Content-Length: 4\r\nX-Bytes: \xff\xfe\r\n\r\nnull", "a header line is not UTF-8"),
    (b"Content-Length: 4\r\nX-Long: " + b"x" * 10000 + b"\r\n\r\nnull",
     "a header line is longer than 4096 bytes"),
    (b"Content-Length: 4\r\n" + b"y" * 300 + b"\r\n\r\nnull",
     "the header line '" + "y" * 40 + "...' has no ':'"),
    (b"Content-Length: 4\r\nContent-Length: lots\r\n\r\nnull",
     "the Content-Length 'lots' is not a number"),
], ids=["json", "utf8", "garbage-after", "garbage-before", "header-not-utf8", "long-header",
        "long-garbage", "second-length"])
def test_a_malformed_message_is_answered_and_the_next_ones_are_read(
        server: Server, bad: bytes, said: str) -> None:
    server.initialize()
    # The messages after it arrive in the same write, joined to its end.
    server.write(bad + frame(PING) + frame(PING) + frame(PING))
    message = server.receive()
    assert message["id"] is None and message["error"]["code"] == -32700
    assert said in message["error"]["message"] and len(message["error"]["message"]) < 200
    for _ in range(3):
        message = server.receive()
        assert message["id"] == "ping" and message["error"]["code"] == -32601
    assert server.finish() == 0
    assert server.errors == b""


@pytest.mark.parametrize("bad, said", [
    (b"Content-Length: lots\r\n\r\n", "the Content-Length 'lots' is not a number"),
    (b"Content-Type: text/plain\r\n\r\n", "the header has no Content-Length"),
    (b"no colon here\r\n\r\n", "has no ':'"),
    (b"X-Long: " + b"x" * 10000 + b"\r\n\r\n", "a header line is longer than 4096 bytes"),
    (b"Content-Length: -4\r\n\r\nnull", "is not a number"),
    (b"Content-Length: 4\r\nContent-Length: 5\r\n\r\nnull", "two Content-Lengths that differ"),
    (b"Content-Length: 67108865\r\n\r\n", "the Content-Length is more than 67108864 bytes"),
    (b"Content-Length: 1000000000000000000\r\n\r\n", "the Content-Length is more than"),
    (b"Content-Length: " + b"9" * 400 + b"\r\n\r\n", "the Content-Length is more than"),
], ids=["not-a-number", "no-length", "no-colon", "long-header", "negative", "two-lengths",
        "too-long", "far-too-long", "digits-without-end"])
def test_a_header_with_no_usable_length_ends_the_session(
        server: Server, bad: bytes, said: str) -> None:
    server.initialize()
    server.write(bad + frame(PING))
    message = server.receive()
    assert message["id"] is None and message["error"]["code"] == -32700
    assert said in message["error"]["message"]
    assert server.wait() == 1
    assert said.encode() in server.errors and b"the session ends" in server.errors


def test_a_length_given_twice_alike_is_one_length(server: Server) -> None:
    server.initialize()
    body = json.dumps(PING).encode()
    server.write(b"Content-Length: %d\r\ncontent-length: %d\r\n\r\n" % (len(body), len(body)) + body)
    assert server.receive()["error"]["code"] == -32601


def test_content_that_never_arrives_is_not_waited_for_in_memory(server: Server) -> None:
    server.initialize()
    # The largest length a header may give, and then the end of the input.
    server.write(b"Content-Length: 67108864\r\n\r\n{")
    assert server.process.stdin is not None
    server.process.stdin.close()
    assert server.wait() == 1


def test_a_long_message_is_read_whole(server: Server) -> None:
    server.initialize()
    uri = "untitled:Untitled-1"
    text = "-- \U0001F983 a line of a long file\n" * 40000 + TYPE_ERROR
    server.open(uri, text)
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert diagnostic["range"]["start"] == position(40001, 5)


def test_other_messages_do_not_postpone_a_check(server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, TYPE_ERROR)
    # A message every 20 ms for three seconds, none of which changes a
    # document: the check runs among them all the same, and is published
    # before the last of them is answered. That it is "before" is a matter
    # of time, which no test of a delay can avoid: the check has three
    # seconds where it needs a quarter of one.
    answered = 0
    published = False
    for _ in range(150):
        server.send(PING)
        time.sleep(0.02)
    while answered < 150:
        message = server.receive()
        if message.get("method") == "textDocument/publishDiagnostics":
            published = True
        else:
            answered += 1
    assert published


def test_messages_that_are_not_requests_are_refused_or_dropped(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    # Empty lines before a header, a header name in another case, a line
    # that ends in LF alone, and a header the server has no use for.
    server.write(b"\r\n\r\ncontent-length:2\nContent-Type: application/vscode-jsonrpc\r\n\r\n[]")
    assert refused(server) == -32600
    server.write(frame(5))
    assert refused(server) == -32600
    server.send({"jsonrpc": "2.0", "id": 1})
    assert server.receive()["error"]["code"] == -32600
    server.send({"jsonrpc": "2.0", "id": [1], "method": "shutdown"})
    assert refused(server) == -32600
    server.send({"jsonrpc": "2.0", "id": 1.5, "method": "shutdown"})
    assert refused(server) == -32600
    server.send({"jsonrpc": "2.0", "id": 7, "method": 7})
    assert server.receive()["error"]["code"] == -32600
    # A response to a request the server never made, and notifications whose
    # parameters are not what the method takes, are dropped.
    server.send({"jsonrpc": "2.0", "id": 3, "result": None})
    for method in ["didOpen", "didChange", "didClose", "didSave"]:
        for params in [None, [], "text", {"textDocument": 4}, {"textDocument": {"uri": 4}}]:
            server.notify(f"textDocument/{method}", params)
    uri = (tmp_path / "main.gob").as_uri()
    server.notify("textDocument/didChange", {
        "textDocument": {"uri": uri, "version": 1}, "contentChanges": [{"text": FIXED}]})
    server.open(uri, TYPE_ERROR)
    server.notify("textDocument/didChange", {
        "textDocument": {"uri": uri, "version": 2},
        "contentChanges": [{"range": {"start": position(0, 0), "end": position(0, 3)}, "text": ""}]})
    server.notify("textDocument/didChange", {
        "textDocument": {"uri": uri, "version": 2}, "contentChanges": []})
    published = server.diagnostics(uri)
    assert published["version"] == 1 and len(published["diagnostics"]) == 1
    assert server.finish() == 0
    assert b"is not open" in server.errors


def test_a_request_id_may_be_a_string(server: Server) -> None:
    assert server.request("shutdown", id="early")["error"]["code"] == -32002
    response = server.request("initialize", {"capabilities": {}}, id="é\U0001F983")
    assert response["result"]["capabilities"]["positionEncoding"] == "utf-16"
    server.open("untitled:Untitled-1", "fun main() { print(1) ; print(2) }\n")
    assert server.diagnostics("untitled:Untitled-1")["diagnostics"] == []
    [edit] = server.request(
        "textDocument/formatting", {"textDocument": {"uri": "untitled:Untitled-1"}}, id="f")["result"]
    assert edit["newText"] == "fun main() {\n\tprint(1)\n\tprint(2)\n}\n"
    assert server.request("shutdown", id="")["result"] is None
    server.notify("exit")
    assert server.wait() == 0


@pytest.mark.parametrize("encoding, start", [("utf-16", 21), ("utf-32", 19)])
def test_a_document_with_crlf_line_ends(server: Server, encoding: str, start: int) -> None:
    server.initialize([encoding])
    uri = "untitled:Untitled-1"
    text = ASTRAL.replace("\n", "\r\n")
    server.open(uri, text)
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert diagnostic["range"] == {"start": position(1, start), "end": position(1, start + 7)}
    messy = 'fun main() { print(1) ; print(2) }\r\n-- \U0001F983 last'
    server.change(uri, messy, 2)
    assert server.diagnostics(uri)["diagnostics"] == []
    [edit] = server.request("textDocument/formatting", {"textDocument": {"uri": uri}})["result"]
    last = 10 if encoding == "utf-16" else 9
    assert edit["range"] == {"start": position(0, 0), "end": position(1, last)}


@pytest.mark.parametrize("encoding, start", [("utf-16", 46), ("utf-32", 44)])
def test_a_file_that_is_not_open_has_columns_in_the_agreed_encoding(
        server: Server, tmp_path: Path, encoding: str, start: int) -> None:
    helper = tmp_path / "Helper.gob"
    helper.write_text(
        'export (twice)\n\nfun twice(n : Int) -> Int { let s = "\U0001F983\U0001F983"; n + s }\n',
        encoding="utf-8")
    server.initialize([encoding])
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n")
    assert server.diagnostics(uri)["diagnostics"] == []
    [diagnostic] = server.diagnostics(helper.as_uri())["diagnostics"]
    assert diagnostic["range"]["start"] == position(2, start)


def test_shutdown_while_documents_wait_to_be_checked(server: Server, tmp_path: Path) -> None:
    server.initialize()
    # The documents and the request arrive together, so every document is
    # still waiting when `shutdown` is read: none is checked after it, and
    # the next message is its answer.
    with server.together():
        for i in range(12):
            server.open((tmp_path / f"m{i}.gob").as_uri(), TYPE_ERROR)
        server.send({"jsonrpc": "2.0", "id": "stop", "method": "shutdown"})
    assert server.receive() == {"jsonrpc": "2.0", "id": "stop", "result": None}
    server.notify("exit")
    assert server.wait() == 0


def test_shutdown_between_two_checks(server: Server, tmp_path: Path) -> None:
    server.initialize()
    with server.together():
        for i in range(12):
            server.open((tmp_path / f"m{i}.gob").as_uri(), TYPE_ERROR)
    # One check has ended, and `shutdown` is sent while others wait or run.
    # However many end before it is read, none is published after its answer.
    assert server.receive()["method"] == "textDocument/publishDiagnostics"
    server.send({"jsonrpc": "2.0", "id": "stop", "method": "shutdown"})
    while (message := server.receive()) != {"jsonrpc": "2.0", "id": "stop", "result": None}:
        assert message.get("method") == "textDocument/publishDiagnostics", message
    server.notify("exit")
    assert server.wait() == 0


def test_two_documents_that_import_each_other(server: Server, tmp_path: Path) -> None:
    server.initialize()
    one = (tmp_path / "One.gob").as_uri()
    two = (tmp_path / "Two.gob").as_uri()
    server.open(one, "export (one)\n\nimport Two (two)\n\nfun one() -> Int = two()\n")
    [missing] = server.diagnostics(one)["diagnostics"]
    assert "Two" in missing["message"]
    server.open(two, "export (two)\n\nimport One (one)\n\nfun two() -> Int = one()\n")
    [refused_two] = server.diagnostics(two)["diagnostics"]
    assert "entry module" in refused_two["message"]
    [refused_one] = server.diagnostics(one)["diagnostics"]
    assert "entry module" in refused_one["message"]
    # Breaking the cycle clears both.
    server.change(two, "export (two)\n\nfun two() -> Int = 2\n", 2)
    assert server.diagnostics(two) == {"uri": two, "version": 2, "diagnostics": []}
    assert server.diagnostics(one) == {"uri": one, "version": 1, "diagnostics": []}


def test_a_path_that_needs_encoding(server: Server, tmp_path: Path) -> None:
    directory = tmp_path / "my dir é"
    directory.mkdir()
    helper = directory / "Helper.gob"
    helper.write_text('export (twice)\n\nfun twice(n : Int) -> Int = n + "2"\n')
    server.initialize()
    uri = (directory / "main.gob").as_uri()
    assert "%20" in uri and "%C3%A9" in uri
    server.open(uri, "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n")
    assert server.diagnostics(uri)["diagnostics"] == []
    # The file that is not open is named as its path encodes.
    assert len(server.diagnostics(helper.as_uri())["diagnostics"]) == 1


def test_a_file_uri_with_a_host(server: Server, tmp_path: Path) -> None:
    (tmp_path / "Helper.gob").write_text("export (twice)\n\nfun twice(n : Int) -> Int = n * 2\n")
    server.initialize()
    uri = "file://localhost" + str(tmp_path / "main.gob")
    server.open(uri, 'import Helper (twice)\n\nfun main() {\n\tprint(twice("2"))\n}\n')
    published = server.diagnostics(uri)
    assert published["uri"] == uri
    assert "String" in published["diagnostics"][0]["message"]


@pytest.mark.parametrize("uri", [
    "git:/repo/main.gob?ref=HEAD",
    "file:///tmp/has space/main.gob",
    "untitled:é",
])
def test_a_uri_that_names_no_file_is_a_document_all_the_same(server: Server, uri: str) -> None:
    server.initialize()
    server.open(uri, TYPE_ERROR)
    published = server.diagnostics(uri)
    assert published["uri"] == uri and len(published["diagnostics"]) == 1
    server.change(uri, "fun main() { print(1) ; print(2) }\n", 2)
    assert server.diagnostics(uri) == {"uri": uri, "version": 2, "diagnostics": []}
    [edit] = server.request("textDocument/formatting", {"textDocument": {"uri": uri}})["result"]
    assert edit["newText"] == "fun main() {\n\tprint(1)\n\tprint(2)\n}\n"


def test_a_fault_of_the_formatter_is_a_request_error(tmp_path: Path) -> None:
    for fault, said in [("garble", "does not parse"), ("refuse", "refused for a test")]:
        server = Server(TURKEY_TEST_FORMAT=fault)
        try:
            server.initialize()
            uri = "untitled:Untitled-1"
            server.open(uri, FIXED)
            assert server.diagnostics(uri)["diagnostics"] == []
            error = server.request("textDocument/formatting", {"textDocument": {"uri": uri}})["error"]
            assert error["code"] == -32803
            assert "the formatter refuses this document" in error["message"]
            assert said in error["message"]
            # A document that does not parse is still no error.
            server.change(uri, "fun main( {\n", 2)
            assert len(server.diagnostics(uri)["diagnostics"]) == 1
            assert server.request(
                "textDocument/formatting", {"textDocument": {"uri": uri}})["result"] == []
            assert server.finish() == 0
        finally:
            server.process.kill()


def test_an_edit_that_changes_no_diagnostic_publishes_nothing(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, TYPE_ERROR)
    assert server.diagnostics(uri)["version"] == 1
    # The same error at the same place in a new text is not published
    # again, so the next message is about the text after it.
    server.change(uri, TYPE_ERROR + "-- and a comment\n", 2)
    server.change(uri, FIXED, 3)
    assert server.diagnostics(uri) == {"uri": uri, "version": 3, "diagnostics": []}


def test_a_published_version_is_the_version_of_the_text_that_was_read(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    main = (tmp_path / "main.gob").as_uri()
    helper = (tmp_path / "Helper.gob").as_uri()
    other = (tmp_path / "other.gob").as_uri()
    good = "export (twice)\n\nfun twice(n : Int) -> Int = n * 2\n"
    server.open(helper, good)
    assert server.diagnostics(helper) == {"uri": helper, "version": 1, "diagnostics": []}
    server.open(main, "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n")
    assert server.diagnostics(main)["diagnostics"] == []
    server.open(other, FIXED)
    assert server.diagnostics(other)["diagnostics"] == []
    # `Helper` changes and another document closes in one breath. Whichever
    # document is checked first reads the second text of `Helper`, and what
    # it finds there is published under that text's version.
    with server.together():
        server.change(helper, 'export (twice)\n\nfun twice(n : Int) -> Int = n + "2"\n', 2)
        server.notify("textDocument/didClose", {"textDocument": {"uri": other}})
    published = server.diagnostics(helper)
    assert published["version"] == 2 and len(published["diagnostics"]) == 1
    # A version the client counts down is still the version of the text.
    server.change(helper, good, 1)
    assert server.diagnostics(helper) == {"uri": helper, "version": 1, "diagnostics": []}


@pytest.mark.parametrize("workers", ["1", "4"])
def test_the_server_works_on_one_worker_and_on_several(tmp_path: Path, workers: str) -> None:
    # The suite runs everything on one worker unless a test says otherwise.
    server = Server(TURKEY_WORKERS=workers)
    try:
        server.initialize()
        uri = (tmp_path / "main.gob").as_uri()
        server.open(uri, TYPE_ERROR)
        assert len(server.diagnostics(uri)["diagnostics"]) == 1
        server.change(uri, FIXED, 2)
        assert server.diagnostics(uri)["diagnostics"] == []
        assert server.finish() == 0
    finally:
        server.process.kill()


def name(text: str, written: str, nth: int = 0) -> dict[str, Any]:
    """The range of the `nth` place `text` writes `written`, counted in code
    points: what a client that agreed on `utf-32` sends, and what any client
    sends for a line with no character above U+FFFF before the place. A
    `written` with two bars in it, `let |n|`, is looked for without them, and
    the range is of what is between them."""
    before, bar, rest = written.partition("|")
    if bar:
        written = rest.partition("|")[0]
        context = before + written + rest.partition("|")[2]
    else:
        before, context = "", written
    offset = -1
    for _ in range(nth + 1):
        offset = text.index(context, offset + 1)
    offset += len(before)
    line = text.count("\n", 0, offset)
    character = offset - (text.rfind("\n", 0, offset) + 1)
    return {"start": position(line, character), "end": position(line, character + len(written))}


def inside(text: str, written: str, nth: int = 0) -> dict[str, int]:
    """A position inside the `nth` place `text` writes `written`: after its
    first character, or at its start when it has one."""
    start = name(text, written, nth)["start"]
    return position(start["line"], start["character"] + (1 if len(written) > 1 else 0))


SHAPES = """\
import Data.Set as Set

type Shape = Circle(Int) | Square { side : Int }

infix Combine (<+>) = join

fun join(a : Shape, b : Shape) -> Int = area(a) + area(b)

fun area(shape : Shape) -> Int = match shape {
	Circle(radius) -> radius * radius
	Square { side = s } -> s * s
}

fun grow(side : Int) -> Shape = Square { side }

fun main() {
	let total = Circle(1) <+> grow(2)
	-- total is what a comment says
	print(total)
	print(Set.contains(Set.new(), "total"))
}
"""

# Each name of `SHAPES` a test asks about, as the place it is written and the
# place its declaration's name is written, each a text and which one of them.
SHAPES_NAMES = {
    "local variable": (("total", 2), ("total", 0)),
    "parameter": (("shape", 1), ("shape", 0)),
    "top-level function": (("area", 0), ("area", 2)),
    "type": (("Shape", 3), ("Shape", 0)),
    "constructor": (("Circle", 2), ("Circle", 0)),
    "pattern variable": (("radius", 1), ("radius", 0)),
    "operator": (("<+>", 1), ("<+>", 0)),
    "operator's function": (("join", 0), ("join", 1)),
    "field label": (("side", 1), ("side", 0)),
    "qualifier": (("Set", 2), ("Set", 1)),
}


@pytest.mark.parametrize("kind", SHAPES_NAMES)
def test_a_definition_is_where_the_name_is_declared(
        server: Server, tmp_path: Path, kind: str) -> None:
    (written, nth), (declared, which) = SHAPES_NAMES[kind]
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, SHAPES)
    assert server.diagnostics(uri)["diagnostics"] == []
    use = name(SHAPES, written, nth)
    expected = {"uri": uri, "range": name(SHAPES, declared, which)}
    assert server.definition(uri, inside(SHAPES, written, nth)) == expected
    # A cursor before the name's first character and one after its last are
    # both on the name.
    assert server.definition(uri, use["start"]) == expected
    assert server.definition(uri, use["end"]) == expected


def test_a_position_on_no_name_has_no_definition(server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, SHAPES)
    assert server.diagnostics(uri)["diagnostics"] == []
    in_comment = inside(SHAPES, "total", 1)
    in_string = inside(SHAPES, "total", 3)
    indentation = position(in_comment["line"], 0)
    for at in [in_comment, in_string, indentation, position(1, 0), position(3, 11),
               inside(SHAPES, "fun"), inside(SHAPES, "match"),
               # Past the end of an empty line, and past the end of the text.
               position(1, 40), position(400, 0)]:
        assert server.definition(uri, at) is None, at
    # A number and a declaration's own name mean nothing else either.
    assert server.definition(uri, inside(SHAPES, "(1)")) is None
    assert server.definition(uri, inside(SHAPES, "main")) is None


def test_a_punned_field_is_defined_twice(server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, SHAPES)
    assert server.diagnostics(uri)["diagnostics"] == []
    found = server.definition(uri, inside(SHAPES, "side", 3))
    assert sorted(found, key=lambda location: location["range"]["start"]["line"]) == [
        {"uri": uri, "range": name(SHAPES, "side", 0)},
        {"uri": uri, "range": name(SHAPES, "side", 2)},
    ]


def test_names_that_touch_are_told_apart(server: Server) -> None:
    server.initialize()
    uri = "untitled:Untitled-1"
    text = "fun main() {\n\tlet a = 1\n\tlet b = 2\n\tprint(a+b)\n}\n"
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    a, b = name(text, "a+b")["start"], name(text, "b)")["start"]
    plus = position(a["line"], a["character"] + 1)
    assert server.definition(uri, a) == {"uri": uri, "range": name(text, "a", 1)}
    # Between `a` and `+` is the start of `+`, which the library declares.
    assert server.definition(uri, plus)["uri"].endswith("/lib/Data/Num.gob")
    assert server.definition(uri, b) == {"uri": uri, "range": name(text, "b", 0)}


def test_a_client_that_takes_links_is_answered_with_links(server: Server, tmp_path: Path) -> None:
    server.initialize(links=True)
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, SHAPES)
    assert server.diagnostics(uri)["diagnostics"] == []
    declared = name(SHAPES, "<+>", 0)
    assert server.definition(uri, inside(SHAPES, "<+>", 1)) == [{
        "originSelectionRange": name(SHAPES, "<+>", 1),
        "targetUri": uri,
        "targetRange": declared,
        "targetSelectionRange": declared,
    }]
    assert len(server.definition(uri, inside(SHAPES, "side", 3))) == 2
    assert server.definition(uri, position(1, 0)) is None


def text_at(location: dict[str, Any]) -> str:
    """The text of the file a location names at its range, which is on one
    line with no character above U+FFFF before its end."""
    assert location["uri"].startswith("file://")
    lines = Path(location["uri"][len("file://"):]).read_text(encoding="utf-8").split("\n")
    start, end = location["range"]["start"], location["range"]["end"]
    assert start["line"] == end["line"]
    return lines[start["line"]][start["character"]:end["character"]]


def test_a_name_from_the_library_is_defined_in_the_library_file(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, SHAPES)
    assert server.diagnostics(uri)["diagnostics"] == []
    library = (ROOT / "lib").as_uri()
    contains = server.definition(uri, inside(SHAPES, "contains"))
    assert contains["uri"] == library + "/Data/Set.gob"
    assert text_at(contains) == "contains"
    # A name the Prelude brings, an operator the library declares, and a
    # type.
    shown = server.definition(uri, inside(SHAPES, "print"))
    assert shown["uri"].startswith(library + "/") and text_at(shown) == "print"
    times = server.definition(uri, inside(SHAPES, "* radius"))
    assert times["uri"] == library + "/Data/Num.gob" and text_at(times) == "*"
    integer = server.definition(uri, inside(SHAPES, "Int"))
    assert integer["uri"].startswith(library + "/") and text_at(integer) == "Int"
    # An import's module name is the module's file, at its start.
    module = server.definition(uri, inside(SHAPES, "Data.Set"))
    assert module == {"uri": library + "/Data/Set.gob",
                      "range": {"start": position(0, 0), "end": position(0, 0)}}


HELPER = "export (twice)\n\nfun twice(count : Int) -> Int = count * 2\n"
USES_HELPER = "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n"


def test_a_name_from_a_file_on_disk_is_defined_in_the_file(
        server: Server, tmp_path: Path) -> None:
    helper = tmp_path / "Helper.gob"
    helper.write_text(HELPER)
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, USES_HELPER)
    assert server.diagnostics(uri)["diagnostics"] == []
    expected = {"uri": helper.as_uri(), "range": name(HELPER, "twice", 1)}
    assert server.definition(uri, inside(USES_HELPER, "twice", 1)) == expected
    # The name in the import list means the same declaration.
    assert server.definition(uri, inside(USES_HELPER, "twice", 0)) == expected
    assert server.definition(uri, inside(USES_HELPER, "Helper")) == {
        "uri": helper.as_uri(), "range": {"start": position(0, 0), "end": position(0, 0)}}


def test_a_name_from_an_open_document_is_defined_in_its_text(
        server: Server, tmp_path: Path) -> None:
    # The file on disk declares nothing: the open document is what is read.
    (tmp_path / "Helper.gob").write_text("export ()\n")
    server.initialize()
    main = (tmp_path / "main.gob").as_uri()
    helper = (tmp_path / "Helper.gob").as_uri()
    moved = "-- \U0001F983\n" + HELPER
    server.open(helper, moved)
    assert server.diagnostics(helper)["diagnostics"] == []
    server.open(main, USES_HELPER)
    assert server.diagnostics(main)["diagnostics"] == []
    assert server.definition(main, inside(USES_HELPER, "twice", 1)) == {
        "uri": helper, "range": name(moved, "twice", 1)}
    # And within the helper itself.
    assert server.definition(helper, inside(moved, "count", 1)) == {
        "uri": helper, "range": name(moved, "count", 0)}


def test_definitions_in_an_untitled_document(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "Helper.gob").write_text(HELPER)
    server = Server()
    try:
        server.initialize(folder=folder)
        uri = "untitled:Untitled-1"
        text = USES_HELPER + "\nfun again(count : Int) -> Int = twice(twice(count))\n"
        server.open(uri, text)
        assert server.diagnostics(uri)["diagnostics"] == []
        # A declaration in the document itself is at the document's URI.
        assert server.definition(uri, inside(text, "count", 1)) == {
            "uri": uri, "range": name(text, "count", 0)}
        assert server.definition(uri, inside(text, "twice", 2)) == {
            "uri": (folder / "Helper.gob").as_uri(), "range": name(HELPER, "twice", 1)}
        assert server.finish() == 0
    finally:
        server.process.kill()


ASTRAL_NAMES = 'fun main() {\n\tlet s = "\U0001F983\U0001F983"; let n = 1\n\tprint("\U0001F983"); print(n)\n\tprint(s)\n}\n'


@pytest.mark.parametrize("encoding, use, declared", [("utf-16", 20, 21), ("utf-32", 19, 19)])
def test_a_definition_after_an_astral_character_is_in_the_agreed_encoding(
        server: Server, tmp_path: Path, encoding: str, use: int, declared: int) -> None:
    server.initialize([encoding])
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, ASTRAL_NAMES)
    assert server.diagnostics(uri)["diagnostics"] == []
    expected = {"uri": uri, "range": {"start": position(1, declared), "end": position(1, declared + 1)}}
    assert server.definition(uri, position(2, use)) == expected
    assert server.definition(uri, position(2, use + 1)) == expected
    # One character earlier is the parenthesis, and not the name.
    assert server.definition(uri, position(2, use - 2)) == print_declaration(server, uri)
    if encoding == "utf-16":
        # A position between the two units of a character is at the character:
        # inside the string, where no name is.
        assert server.definition(uri, position(2, 9)) is None


def print_declaration(server: Server, uri: str) -> Any:
    return server.definition(uri, position(3, 2))


@pytest.mark.parametrize("encoding, declared", [("utf-16", 24), ("utf-32", 22)])
def test_a_definition_in_a_file_that_is_not_open_is_in_the_agreed_encoding(
        server: Server, tmp_path: Path, encoding: str, declared: int) -> None:
    helper = tmp_path / "Helper.gob"
    helper.write_text(
        'export (flock, count)\n\nlet flock = "\U0001F983\U0001F983"; let count = 2\n',
        encoding="utf-8")
    server.initialize([encoding])
    uri = (tmp_path / "main.gob").as_uri()
    text = "import Helper (flock, count)\n\nfun main() {\n\tprint(flock)\n\tprint(count)\n}\n"
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    assert server.definition(uri, inside(text, "count", 1)) == {
        "uri": helper.as_uri(),
        "range": {"start": position(2, declared), "end": position(2, declared + 5)}}


def test_a_request_after_an_edit_is_answered_for_the_edited_text(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, USES_HELPER.replace("import Helper (twice)\n", HELPER.split("\n\n")[1]))
    assert server.diagnostics(uri)["diagnostics"] == []
    # The edit and the request arrive together, so no check of the edited
    # text has run when the request is read. The edit moves every name down
    # two lines and adds a type error: the answer is for the text as edited,
    # and what its check found is published first.
    edited = 'let wrong : Int = "no"\n\n' + HELPER.split("\n\n")[1] + USES_HELPER.split("\n", 1)[1]
    with server.together():
        server.change(uri, edited, 2)
        server.send({"jsonrpc": "2.0", "id": "after", "method": "textDocument/definition",
                     "params": {"textDocument": {"uri": uri},
                                "position": inside(edited, "twice", 1)}})
    published = server.diagnostics(uri)
    assert published["version"] == 2 and len(published["diagnostics"]) == 1
    assert server.receive() == {"jsonrpc": "2.0", "id": "after", "result": {
        "uri": uri, "range": name(edited, "twice", 0)}}
    # The check the edit asked for has run: nothing more is published.
    assert server.definition(uri, inside(edited, "count", 1)) == {
        "uri": uri, "range": name(edited, "count", 0)}


def test_a_request_after_an_edit_to_an_imported_document(server: Server, tmp_path: Path) -> None:
    server.initialize()
    main = (tmp_path / "main.gob").as_uri()
    helper = (tmp_path / "Helper.gob").as_uri()
    server.open(helper, HELPER)
    assert server.diagnostics(helper)["diagnostics"] == []
    server.open(main, USES_HELPER)
    assert server.diagnostics(main)["diagnostics"] == []
    asked = inside(USES_HELPER, "twice", 1)
    assert server.definition(main, asked) == {"uri": helper, "range": name(HELPER, "twice", 1)}
    # The declaration moves in the other document, and the request names
    # this one, whose text is as it was: the answer is where the declaration
    # is now.
    moved = HELPER.replace("fun", "-- Doubles.\nfun")
    with server.together():
        server.change(helper, moved, 2)
        server.send({"jsonrpc": "2.0", "id": "after", "method": "textDocument/definition",
                     "params": {"textDocument": {"uri": main}, "position": asked}})
    assert server.receive() == {"jsonrpc": "2.0", "id": "after", "result": {
        "uri": helper, "range": name(moved, "twice", 1)}}


def test_a_document_with_a_type_error_still_has_definitions(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, TYPE_ERROR)
    assert len(server.diagnostics(uri)["diagnostics"]) == 1
    assert server.definition(uri, name(TYPE_ERROR, "(n)")["end"]) is None
    assert server.definition(uri, inside(TYPE_ERROR, "(n)")) == {
        "uri": uri, "range": name(TYPE_ERROR, "let |n|")}


def test_a_document_with_an_undefined_name_still_has_definitions(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    text = ("fun area(r : Int) -> Int = r * r\n\n"
            "fun main() {\n\tprint(area(2) + missing)\n}\n")
    server.open(uri, text)
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert diagnostic["message"] == "'missing' is not defined"
    assert server.definition(uri, inside(text, "area(2)")) == {
        "uri": uri, "range": name(text, "fun |area|")}
    assert server.definition(uri, inside(text, "r * r")) == {
        "uri": uri, "range": name(text, "(|r| :")}
    # The name that did not resolve has no declaration to answer with.
    assert server.definition(uri, inside(text, "missing")) is None


def test_an_undefined_name_in_an_imported_file_leaves_the_document_its_definitions(
        server: Server, tmp_path: Path) -> None:
    helper = tmp_path / "Helper.gob"
    helper.write_text("export (twice)\n\nfun twice(n : Int) -> Int = n * missing\n")
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    text = "import Helper (twice)\n\nfun main() {\n\tprint(twice(2))\n}\n"
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    [diagnostic] = server.diagnostics(helper.as_uri())["diagnostics"]
    assert diagnostic["message"] == "'missing' is not defined"
    assert server.definition(uri, inside(text, "twice(2)")) == {
        "uri": helper.as_uri(), "range": name(helper.read_text(), "fun |twice|")}
    assert server.definition(uri, inside(text, "print")) is not None


def test_a_document_that_does_not_parse_has_no_definitions(
        server: Server, tmp_path: Path) -> None:
    server.initialize()
    uri = (tmp_path / "main.gob").as_uri()
    broken = "fun main() {\n\tlet n = 1\n\tprint(n\n}\n"
    server.open(uri, broken)
    assert len(server.diagnostics(uri)["diagnostics"]) == 1
    assert server.definition(uri, inside(broken, "(n")) is None
    # Nothing of the text that parsed before it is answered from either.
    server.change(uri, FIXED, 2)
    assert server.diagnostics(uri)["diagnostics"] == []
    assert server.definition(uri, inside(FIXED, "(n)")) == {
        "uri": uri, "range": name(FIXED, "let |n|")}
    with server.together():
        server.change(uri, "\n" + broken, 3)
        server.send({"jsonrpc": "2.0", "id": "after", "method": "textDocument/definition",
                     "params": {"textDocument": {"uri": uri},
                                "position": inside(FIXED, "(n)")}})
    assert len(server.diagnostics(uri)["diagnostics"]) == 1
    assert server.receive() == {"jsonrpc": "2.0", "id": "after", "result": None}


def test_a_malformed_definition_request_is_an_error(server: Server) -> None:
    server.initialize()
    for params in [None, [1, 2], {"textDocument": {"uri": "untitled:None"}},
                   {"textDocument": {"uri": "untitled:None"}, "position": {"line": 0}},
                   {"position": position(0, 0)}]:
        assert server.request("textDocument/definition", params)["error"]["code"] == -32602


def test_a_definition_in_a_document_that_is_not_open_is_none(server: Server) -> None:
    server.initialize()
    uri = "untitled:Untitled-1"
    assert server.definition(uri, position(0, 0)) is None
    # A request sent before the document closed and read after it.
    server.open(uri, FIXED)
    assert server.diagnostics(uri)["diagnostics"] == []
    at = inside(FIXED, "(n)")
    assert server.definition(uri, at) is not None
    with server.together():
        server.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
        server.send({"jsonrpc": "2.0", "id": "late", "method": "textDocument/definition",
                     "params": {"textDocument": {"uri": uri}, "position": at}})
    assert server.receive() == {"jsonrpc": "2.0", "id": "late", "result": None}


@pytest.mark.parametrize("encoding", ["utf-16", "utf-32"])
@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_position_past_the_end_of_a_line_is_at_its_end(
        server: Server, encoding: str, ending: str) -> None:
    server.initialize([encoding])
    uri = "untitled:Untitled-1"
    text = "export (same)\n\nfun same(count : Int) -> Int = count\n".replace("\n", ending)
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    declared = name(text, "count", 0)
    end = name(text, "count", 1)["end"]
    # The end of the line, the character after it, which a line that ends in
    # CRLF has and is no part of the line, and one far past both.
    for character in [end["character"], end["character"] + 1, 200]:
        assert server.definition(uri, position(end["line"], character)) == {
            "uri": uri, "range": declared}, character
    # The same past the end of a line that ends in no name.
    assert server.definition(uri, position(0, 200)) is None


CREATED, CHANGED, DELETED = 1, 2, 3
USES_B = "import B (b)\n\nfun main() {\n\tprint(b())\n}\n"
GOOD_B = "export (b)\n\nfun b() -> Int = 1\n"


def test_a_definition_follows_a_file_that_changes_on_disk(server: Server, tmp_path: Path) -> None:
    file = tmp_path / "B.gob"
    file.write_text(GOOD_B)
    server.initialize(watching=True)
    uri = (tmp_path / "A.gob").as_uri()
    server.open(uri, USES_B)
    assert server.diagnostics(uri)["diagnostics"] == []
    assert server.definition(uri, inside(USES_B, "b()")) == {
        "uri": file.as_uri(), "range": name(GOOD_B, "fun |b|")}
    # The declaration moves down two lines, and nothing is said about `A`.
    moved = "export (b)\n\n-- One.\n-- Two.\nfun b() -> Int = 1\n"
    file.write_text(moved)
    server.watched((file, CHANGED))
    assert server.definition(uri, inside(USES_B, "b()")) == {
        "uri": file.as_uri(), "range": name(moved, "fun |b|")}


def test_a_file_fixed_on_disk_is_cleared(server: Server, tmp_path: Path) -> None:
    file = tmp_path / "B.gob"
    file.write_text('export (b)\n\nfun b() -> Int = "one"\n')
    server.initialize(watching=True)
    uri = (tmp_path / "A.gob").as_uri()
    server.open(uri, USES_B)
    assert server.diagnostics(uri)["diagnostics"] == []
    assert len(server.diagnostics(file.as_uri())["diagnostics"]) == 1
    file.write_text(GOOD_B)
    server.watched((file, CHANGED))
    assert server.diagnostics(file.as_uri()) == {"uri": file.as_uri(), "diagnostics": []}
    # And broken again, which only the file's reader is checked for.
    other = (tmp_path / "other.gob").as_uri()
    server.open(other, FIXED)
    assert server.diagnostics(other)["diagnostics"] == []
    file.write_text('export (b)\n\nfun b() -> Int = "one"\n')
    server.watched((file, CHANGED))
    assert len(server.diagnostics(file.as_uri())["diagnostics"]) == 1


def test_a_file_that_appears_or_goes_is_noticed(server: Server, tmp_path: Path) -> None:
    file = tmp_path / "B.gob"
    server.initialize(watching=True)
    uri = (tmp_path / "A.gob").as_uri()
    server.open(uri, USES_B)
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert "cannot find module 'B'" in diagnostic["message"]
    file.write_text(GOOD_B)
    server.watched((file, CREATED))
    assert server.diagnostics(uri)["diagnostics"] == []
    file.unlink()
    server.watched((file, DELETED))
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert "cannot find module 'B'" in diagnostic["message"]


def test_a_file_that_appears_may_come_before_the_module_a_program_read(
        server: Server, tmp_path: Path) -> None:
    server.initialize(watching=True)
    uri = (tmp_path / "A.gob").as_uri()
    text = "import Data.Set as Set\n\nfun main() {\n\tprint(len(Set.elements(Set.new())))\n}\n"
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    # The program's own `Data.Set`, which its latest check read no file for.
    (tmp_path / "Data").mkdir()
    own = tmp_path / "Data" / "Set.gob"
    own.write_text("export (one)\n\nfun one() -> Int = 1\n")
    server.watched((own, CREATED))
    assert len(server.diagnostics(uri)["diagnostics"]) >= 1


def test_a_change_on_disk_to_an_open_document_is_ignored(server: Server, tmp_path: Path) -> None:
    file = tmp_path / "B.gob"
    file.write_text(GOOD_B)
    other = tmp_path / "C.gob"
    other.write_text("export (c)\n\nfun c() -> Int = 1\n")
    server.initialize(watching=True)
    uri = (tmp_path / "A.gob").as_uri()
    text = "import B (b)\nimport C (c)\n\nfun main() {\n\tprint(b() + c())\n}\n"
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    server.open(file.as_uri(), GOOD_B)
    assert server.diagnostics(file.as_uri())["diagnostics"] == []
    # Opening `B` has `A` checked again, which this waits for.
    settled(server, uri)
    # `C` breaks on disk and nothing says so, which a check of `A` would
    # find and publish. The change that is reported is to the file of an
    # open document, whose text is what is read, so no check follows it:
    # `A` is answered from the check it has, with nothing published first.
    other.write_text('export (c)\n\nfun c() -> Int = "one"\n')
    file.write_text("this is not a program\n")
    server.watched((file, CHANGED))
    assert server.definition(uri, inside(text, "b()")) == {
        "uri": file.as_uri(), "range": name(GOOD_B, "fun |b|")}
    # The same report of `C` has `A` checked.
    server.watched((other, CHANGED))
    assert len(server.diagnostics(other.as_uri())["diagnostics"]) == 1


def test_a_directory_that_goes_or_appears_is_noticed(server: Server, tmp_path: Path) -> None:
    directory = tmp_path / "Lib"
    directory.mkdir()
    (directory / "B.gob").write_text(GOOD_B)
    server.initialize(watching=True)
    uri = (tmp_path / "A.gob").as_uri()
    text = "import Lib.B (b)\n\nfun main() {\n\tprint(b())\n}\n"
    server.open(uri, text)
    assert server.diagnostics(uri)["diagnostics"] == []
    # A client may report a directory alone, and none of the files in it.
    # One that goes has the documents checked that read a file under it.
    shutil.rmtree(directory)
    server.watched((directory, DELETED))
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert "cannot find module 'Lib.B'" in diagnostic["message"]
    # One that appears, where modules of the program could be.
    directory.mkdir()
    (directory / "B.gob").write_text(GOOD_B)
    server.watched((directory, CREATED))
    assert server.diagnostics(uri)["diagnostics"] == []
    # A file that is no module's, and a directory no file was read from,
    # have nothing checked again: `A` would be found broken if it were.
    (directory / "B.gob").write_text("this is not a program\n")
    (tmp_path / "notes.txt").write_text("notes\n")
    (tmp_path / "Other").mkdir()
    (tmp_path / "Other").rmdir()
    server.watched((tmp_path / "notes.txt", CREATED), (tmp_path / "notes.txt", CHANGED),
                   (tmp_path / "Other", DELETED))
    assert server.definition(uri, inside(text, "b()")) == {
        "uri": (directory / "B.gob").as_uri(), "range": name(GOOD_B, "fun |b|")}


def test_a_client_that_does_not_watch_is_asked_nothing(server: Server, tmp_path: Path) -> None:
    # `initialize` reads no registration here, and the next message read is
    # the answer to a request.
    server.initialize()
    assert server.definition((tmp_path / "A.gob").as_uri(), position(0, 0)) is None


def test_a_client_may_refuse_to_watch(server: Server, tmp_path: Path) -> None:
    server.request("initialize", {"processId": None, "rootUri": None, "capabilities": {
        "workspace": {"didChangeWatchedFiles": {"dynamicRegistration": True}}}})
    server.notify("initialized", {})
    asked = server.receive()
    server.send({"jsonrpc": "2.0", "id": asked["id"],
                 "error": {"code": -32601, "message": "no"}})
    uri = (tmp_path / "main.gob").as_uri()
    server.open(uri, FIXED)
    assert server.diagnostics(uri)["diagnostics"] == []
    assert server.finish() == 0
    assert b"the client refused a request" in server.errors


def test_an_editors_own_files_have_nothing_checked_again(server: Server, tmp_path: Path) -> None:
    server.initialize(watching=True)
    uri = (tmp_path / "A.gob").as_uri()
    server.open(uri, USES_B)
    [diagnostic] = server.diagnostics(uri)["diagnostics"]
    assert "cannot find module 'B'" in diagnostic["message"]
    # The module is there now and nothing says so, which a check of `A`
    # would find and publish. What is reported is what an editor leaves
    # around a write: a probe file and a swap file, made and removed, and a
    # directory where no module of the program could be.
    (tmp_path / "B.gob").write_text(GOOD_B)
    (tmp_path / ".cache").mkdir()
    server.watched((tmp_path / "4913", CREATED), (tmp_path / "4913", DELETED),
                   (tmp_path / ".A.gob.swp", DELETED), (tmp_path / ".cache", CREATED),
                   (tmp_path / ".cache", DELETED), (tmp_path / "build" / "Out", DELETED))
    assert server.definition(uri, position(0, 0)) is None
    # A directory that goes where its modules could be has it checked.
    server.watched((tmp_path / "Lib", DELETED))
    assert server.diagnostics(uri)["diagnostics"] == []
