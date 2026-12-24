from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = REPO_ROOT / "tests" / "fixtures"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class SonbookServer:
    """A real Sonbook server process with its own data directory."""

    def __init__(self, data_dir: Path, env: dict[str, str] | None = None) -> None:
        self.data_dir = data_dir
        self.extra_env = dict(env or {})
        self.proc: subprocess.Popen[str] | None = None
        self.base_url: str | None = None
        self.port = _free_port()

    def start(self) -> "SonbookServer":
        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        env["SONBOOK_DATA_DIR"] = str(self.data_dir)
        env["SONBOOK_HOST"] = "127.0.0.1"
        env["SONBOOK_PORT"] = str(self.port)
        env["PYTHONUNBUFFERED"] = "1"
        # Automated tests never load the real Kokoro model.
        env["SONBOOK_TTS_PROVIDER"] = "stub"
        env["SONBOOK_STUB_TTS_DURATION_MS"] = "1000"
        env.update(self.extra_env)
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "sonbook"],
            cwd=REPO_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.base_url = f"http://127.0.0.1:{self.port}"
        try:
            self._wait_until_healthy()
        except Exception:
            self.stop()
            raise
        return self

    def _wait_until_healthy(self, timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        with httpx.Client(timeout=0.5) as client:
            while time.monotonic() < deadline:
                assert self.proc is not None
                if self.proc.poll() is not None:
                    raise RuntimeError(f"sonbook server exited early:\n{self.output()}")
                try:
                    response = client.get(f"{self.base_url}/api/health")
                    if response.status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(0.05)
        raise RuntimeError(f"sonbook server did not become healthy:\n{self.output()}")

    def output(self) -> str:
        if self.proc is None or self.proc.stdout is None:
            return ""
        if self.proc.poll() is not None:
            return self.proc.stdout.read()
        return ""

    def stop(self) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        if self.proc.stdout is not None:
            self.proc.stdout.close()
        self.proc = None
        if self.base_url is not None:
            self.base_url = None


@pytest.fixture
def server_factory(tmp_path: Path) -> Callable[..., SonbookServer]:
    created: list[SonbookServer] = []

    def start(
        data_dir: Path | None = None, env: dict[str, str] | None = None
    ) -> SonbookServer:
        directory = data_dir if data_dir is not None else tmp_path / f"data-{len(created)}"
        server = SonbookServer(directory, env=env).start()
        created.append(server)
        return server

    yield start
    for server in created:
        server.stop()


@pytest.fixture
def server(server_factory: Callable[[Path | None], SonbookServer]) -> SonbookServer:
    return server_factory(None)


@pytest.fixture
def client(server: SonbookServer):
    assert server.base_url is not None
    with httpx.Client(base_url=server.base_url, timeout=15.0) as client:
        yield client


@pytest.fixture
def upload() -> Callable[..., httpx.Response]:
    def _upload(
        client: httpx.Client,
        filename: str,
        content_type: str = "application/epub+zip",
    ) -> httpx.Response:
        path = FIXTURES / filename
        with path.open("rb") as handle:
            return client.post("/api/books", files={"file": (filename, handle, content_type)})

    return _upload


@pytest.fixture
def wait_for_import() -> Callable[..., dict]:
    def _wait(client: httpx.Client, book_id: str, timeout: float = 20.0) -> dict:
        deadline = time.monotonic() + timeout
        last: dict | None = None
        while time.monotonic() < deadline:
            response = client.get(f"/api/books/{book_id}")
            assert response.status_code == 200, response.text
            last = response.json()
            if last["status"] != "importing":
                return last
            time.sleep(0.02)
        raise AssertionError(f"book {book_id} was still importing; last={last!r}")

    return _wait


STUB_TTS_LOG = "stub-tts-calls.jsonl"


@pytest.fixture
def tts_calls() -> Callable[[Path], list[dict]]:
    """Read the stub TTS provider's call log for the test-only observability."""

    def _read(data_dir: Path) -> list[dict]:
        path = Path(data_dir) / STUB_TTS_LOG
        if not path.is_file():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    return _read
