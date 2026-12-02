"""`turkey lsp`, the language server in `src/Turkey/LSP/`.

Each test starts the real server and talks to it over its standard input and
output, as an editor does: it writes framed JSON-RPC messages and reads what
comes back. Everything the server writes to its standard output must be a
framed message, so a stray byte there fails the read.

The server waits for a pause in the messages before it checks a document, so
a test never sleeps: it reads until the message it expects arrives, and the
read gives up after `PATIENCE` seconds.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest

from tests import bootc, toolchain

ROOT = bootc.REPO_ROOT
PATIENCE = 120

TYPE_ERROR = 'fun main() {\n\tlet n : Int = "one"\n\tprint(n)\n}\n'
FIXED = "fun main() {\n\tlet n : Int = 1\n\tprint(n)\n}\n"


class Server:
    """One `turkey lsp` process and the messages it has written."""

    def __init__(self, cwd: Path = ROOT, **variables: str) -> None:
        self.process = subprocess.Popen(
            toolchain.command(bootc.binary(), "lsp"), cwd=cwd,
            env=dict(os.environ, **variables),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.messages: queue.Queue[Any] = queue.Queue()
        self.next_id = 0
        self.errors = b""
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_errors, daemon=True).start()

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
        assert self.process.stdin is not None
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def send(self, message: dict[str, Any]) -> None:
        self.write(frame(message))

    def notify(self, method: str, params: Any = None) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def receive(self) -> Any:
        message = self.messages.get(timeout=PATIENCE)
        if isinstance(message, Exception):
            raise message
        return message

    def request(self, method: str, params: Any = None) -> Any:
        """Sends a request and returns its response, whole: a response is
        told from a notification by its id."""
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        while True:
            message = self.receive()
            if message.get("id") == self.next_id and "method" not in message:
                return message

    def initialize(self, encodings: list[str] | None = None, folder: Path | None = None,
                   options: Any = None) -> Any:
        general = {} if encodings is None else {"positionEncodings": encodings}
        result = self.request("initialize", {
            "processId": None,
            "rootUri": None if folder is None else folder.as_uri(),
            "capabilities": {"general": general},
            "initializationOptions": options,
        })["result"]
        self.notify("initialized", {})
        return result

    def open(self, uri: str, text: str, version: int = 1) -> None:
        self.notify("textDocument/didOpen", {"textDocument": {
            "uri": uri, "languageId": "turkey", "version": version, "text": text}})

    def change(self, uri: str, text: str, version: int) -> None:
        self.notify("textDocument/didChange", {
            "textDocument": {"uri": uri, "version": version},
            "contentChanges": [{"text": text}]})

    def diagnostics(self, uri: str) -> Any:
        """The parameters of the next `publishDiagnostics` for `uri`."""
        while True:
            message = self.receive()
            if (message.get("method") == "textDocument/publishDiagnostics"
                    and message["params"]["uri"] == uri):
                return message["params"]

    def finish(self) -> int:
        """Shuts the server down and returns its exit status."""
        assert self.request("shutdown")["result"] is None
        self.notify("exit")
        return self.wait()

    def wait(self) -> int:
        status = self.process.wait(timeout=PATIENCE)
        with pytest.raises(EOFError):
            while True:
                self.receive()
        return status


def frame(message: Any) -> bytes:
    body = json.dumps(message).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


@pytest.fixture
def server():
    started = Server()
    yield started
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
    [edit] = server.request("textDocument/formatting", {"textDocument": {"uri": uri}})["result"]
    assert edit["range"] == {"start": position(0, 0), "end": position(1, character)}
    assert edit["newText"] == format_stdin(text)


def test_formatting_a_formatted_document_makes_no_edit(server: Server) -> None:
    server.initialize()
    server.open("untitled:Untitled-1", FIXED)
    result = server.request("textDocument/formatting", {"textDocument": {"uri": "untitled:Untitled-1"}})
    assert result["result"] == []


def test_formatting_a_document_that_does_not_parse_makes_no_edit(server: Server) -> None:
    server.initialize()
    uri = "untitled:Untitled-1"
    server.open(uri, "fun main( {\n")
    assert server.request("textDocument/formatting", {"textDocument": {"uri": uri}})["result"] == []
    assert len(server.diagnostics(uri)["diagnostics"]) == 1
    # A document that did not parse leaves nothing behind for the next request.
    server.change(uri, "fun main() { print(1) ; print(2) }\n", 2)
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


def test_malformed_input_is_answered_and_the_server_goes_on(
        server: Server, tmp_path: Path) -> None:
    server.initialize()

    def refused() -> Any:
        message = server.receive()
        assert message["id"] is None
        return message["error"]["code"]

    server.write(b"Content-Length: 9\r\n\r\n{\"a\": 1,,")
    assert refused() == -32700
    server.write(b"Content-Length: 2\r\n\r\n\xff\xfe")
    assert refused() == -32700
    server.write(b"Content-Length: lots\r\n\r\n")
    assert refused() == -32700
    server.write(b"Content-Type: text/plain\r\n\r\n")
    assert refused() == -32700
    server.write(b"no colon here\r\n\r\n")
    assert refused() == -32700
    server.write(b"X-Long: " + b"x" * 10000 + b"\r\n\r\n")
    assert refused() == -32700
    server.write(b"\r\n\r\ncontent-length:2\nContent-Type: application/vscode-jsonrpc\r\n\r\n[]")
    assert refused() == -32600
    server.send({"jsonrpc": "2.0", "id": 1})
    assert server.receive()["error"]["code"] == -32600
    server.send({"jsonrpc": "2.0", "id": [1], "method": "shutdown"})
    assert refused() == -32600
    server.send({"jsonrpc": "2.0", "id": 7, "method": 7})
    assert server.receive()["error"]["code"] == -32600
    # A response to a request the server never made, and notifications whose
    # parameters are not what the method takes, are dropped.
    server.send({"jsonrpc": "2.0", "id": 3, "result": None})
    for method in ["didOpen", "didChange", "didClose", "didSave"]:
        for params in [None, [], {"textDocument": 4}, {"textDocument": {"uri": 4}}]:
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


def test_the_server_works_on_one_worker(tmp_path: Path) -> None:
    server = Server(TURKEY_WORKERS="1")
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
