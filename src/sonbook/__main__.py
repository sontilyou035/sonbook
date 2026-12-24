from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

import uvicorn

from .app import create_app
from .tts import TtsUnavailableError

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _lan_addresses() -> list[str]:
    hostname = socket.gethostname()
    if not hostname:
        return []
    try:
        infos = socket.getaddrinfo(hostname, None, socket.AF_INET)
    except OSError:
        return []
    addresses: list[str] = []
    for info in infos:
        address = info[4][0]
        if not address.startswith("127.") and address not in addresses:
            addresses.append(address)
    return addresses


def main() -> None:
    data_dir = Path(os.environ.get("SONBOOK_DATA_DIR", _REPO_ROOT / "data"))
    web_dir = Path(os.environ.get("SONBOOK_WEB_DIR", _REPO_ROOT / "web" / "dist"))
    host = os.environ.get("SONBOOK_HOST", "0.0.0.0")
    port = int(os.environ.get("SONBOOK_PORT", "8000"))
    log_level = os.environ.get("SONBOOK_LOG_LEVEL", "info")

    try:
        app = create_app(data_dir=data_dir, web_dir=web_dir)
    except TtsUnavailableError as exc:
        print(f"Sonbook 无法启动：{exc}", file=sys.stderr, flush=True)
        raise SystemExit(1) from exc

    if host in {"0.0.0.0", "::"}:
        print(f"Sonbook：本机访问 http://localhost:{port}", flush=True)
        hostname = socket.gethostname()
        if hostname:
            print(f"        局域网访问 http://{hostname}:{port}", flush=True)
        for address in _lan_addresses():
            print(f"        局域网访问 http://{address}:{port}", flush=True)

    uvicorn.run(app, host=host, port=port, log_level=log_level)


if __name__ == "__main__":
    main()
