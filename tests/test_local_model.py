"""Local OpenAI-compatible servers, and the errors a first run should see.

The HTTP server in this file is fake. It does not call Ollama, llama.cpp, or
any hosted model.
"""

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from claimcheck.cli import main
from claimcheck.errors import ConfigError
from claimcheck.llm import LLAMACPP_BASE_URL, OLLAMA_BASE_URL, load_config_from_env


class _QuietHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        server = self.server
        assert isinstance(server, _FakeServer)
        server.requests.append(
            (
                self.path,
                {key.lower(): value for key, value in self.headers.items()},
                body,
            )
        )
        payload = json.dumps({"choices": [{"message": {"content": server.response}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        return


class _FakeServer(ThreadingHTTPServer):
    def __init__(self, response: str) -> None:
        super().__init__(("127.0.0.1", 0), _QuietHandler)
        self.response = response
        self.requests: list[tuple[str, dict[str, str], bytes]] = []


def test_ollama_and_llamacpp_need_no_key_and_do_not_connect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CLAIMCHECK_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("CLAIMCHECK_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("CLAIMCHECK_MODEL", "llama3.2")
    monkeypatch.setenv("CLAIMCHECK_PROVIDER", "ollama")
    ollama = load_config_from_env()
    assert ollama.base_url == OLLAMA_BASE_URL
    assert ollama.api_key is None
    monkeypatch.setenv("CLAIMCHECK_PROVIDER", "llama.cpp")
    llamacpp = load_config_from_env()
    assert llamacpp.base_url == LLAMACPP_BASE_URL
    assert llamacpp.api_key is None


def test_openai_without_a_key_does_not_call_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAIMCHECK_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("CLAIMCHECK_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CLAIMCHECK_PROVIDER", raising=False)
    monkeypatch.setenv("CLAIMCHECK_MODEL", "gpt-test")

    def explode(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("the OpenAI host was called without a key")

    monkeypatch.setattr("urllib.request.urlopen", explode)
    with pytest.raises(ConfigError, match="No API key is set"):
        load_config_from_env()


def test_unsupported_provider_and_host_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAIMCHECK_MODEL", "claude")
    monkeypatch.setenv("CLAIMCHECK_API_KEY", "sk-test")
    monkeypatch.setenv("CLAIMCHECK_PROVIDER", "anthropic")
    with pytest.raises(ConfigError, match="Unsupported provider"):
        load_config_from_env()
    monkeypatch.delenv("CLAIMCHECK_PROVIDER", raising=False)
    monkeypatch.setenv("CLAIMCHECK_BASE_URL", "https://api.anthropic.com/v1")
    with pytest.raises(ConfigError, match="Anthropic"):
        load_config_from_env()
    monkeypatch.setenv("CLAIMCHECK_BASE_URL", "https://api.openai.com/v1/chat/completions")
    with pytest.raises(ConfigError, match="chat/completions"):
        load_config_from_env()


def test_fake_server_speaks_openai_chat_completions_without_a_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    quote = "The widget function returns a widget."
    readme = tmp_path / "README.md"
    readme.write_text(f"# Demo\n\n{quote}\n", encoding="utf-8")
    content = json.dumps(
        {
            "claims": [
                {
                    "text": quote,
                    "kind": "feature",
                    "quote": quote,
                    "line": 3,
                    "checkable": True,
                    "skip_reason": None,
                }
            ]
        }
    )
    server = _FakeServer(content)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    _wait_until_listening(port)
    monkeypatch.setenv("CLAIMCHECK_PROVIDER", "ollama")
    monkeypatch.setenv("CLAIMCHECK_BASE_URL", f"http://127.0.0.1:{port}/v1")
    monkeypatch.setenv("CLAIMCHECK_MODEL", "fake-local")
    monkeypatch.delenv("CLAIMCHECK_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    try:
        code = main(["extract", str(tmp_path)])
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "widget function" in captured.out
    assert len(server.requests) == 1
    path, headers, body = server.requests[0]
    assert path == "/v1/chat/completions"
    assert "authorization" not in headers
    payload = json.loads(body)
    assert payload["model"] == "fake-local"
    assert payload["messages"][0]["role"] == "system"


def _wait_until_listening(port: int) -> None:
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                return
        except OSError:
            time.sleep(0.01)
    raise RuntimeError(f"fake server did not listen on {port}")


def test_cli_errors_for_an_empty_repo_and_a_readme_with_no_claims(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    code = main(["scan", str(empty), "--replay", "examples/sample_extract_response.json"])
    assert code == 2
    assert "is empty" in capsys.readouterr().err

    blank = tmp_path / "blank"
    blank.mkdir()
    (blank / "README.md").write_text("\n", encoding="utf-8")
    code = main(["extract", str(blank), "--replay", "examples/sample_extract_response.json"])
    assert code == 2
    assert "is empty" in capsys.readouterr().err

    quiet = tmp_path / "quiet"
    quiet.mkdir()
    (quiet / "README.md").write_text("# Notes\n\nA quiet project.\n", encoding="utf-8")
    replay = tmp_path / "none.json"
    replay.write_text('{"claims": []}\n', encoding="utf-8")
    code = main(["extract", str(quiet), "--replay", str(replay)])
    captured = capsys.readouterr()
    assert code == 1
    assert "The README has no claims to check." in captured.err
    assert "No claims were extracted." in captured.out
    out = tmp_path / "out"
    code = main(["scan", str(quiet), "--replay", str(replay), "--output-dir", str(out)])
    assert code == 1
    assert "The README has no claims to check." in capsys.readouterr().err
    assert (out / "report.json").is_file()
