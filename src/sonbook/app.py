from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import router
from .generation import GenerationService
from .importer import ImportWorker
from .store import Store
from .tts import CacheKeyLocks, TtsService
from .tts_providers import KOKORO_BACKGROUND_THREADS, create_tts_provider

_REPO_ROOT = Path(__file__).resolve().parents[2]


def create_app(data_dir: Path | None = None, web_dir: Path | None = None) -> FastAPI:
    data_path = (
        Path(data_dir) if data_dir is not None else _REPO_ROOT / "data"
    ).expanduser().resolve()
    data_path.mkdir(parents=True, exist_ok=True)
    web_path = (
        Path(web_dir) if web_dir is not None else _REPO_ROOT / "web" / "dist"
    ).expanduser().resolve()

    store = Store(data_path / "sonbook.sqlite3")
    store.initialize()
    key_locks = CacheKeyLocks()
    tts = TtsService(
        store,
        data_path,
        create_tts_provider(data_path),
        key_locks=key_locks,
    )
    tts.start()
    background_enabled = os.environ.get(
        "SONBOOK_BACKGROUND_GENERATION", "on"
    ).strip().lower() not in {"off", "0", "false", "no", "disabled"}
    if background_enabled:
        background_tts = TtsService(
            store,
            data_path,
            create_tts_provider(
                data_path, num_threads=KOKORO_BACKGROUND_THREADS
            ),
            key_locks=key_locks,
        )
        background_tts.start()
    else:
        background_tts = tts
    generation = GenerationService(
        store, data_path, background_tts, enabled=background_enabled
    )
    worker = ImportWorker(
        store, data_path / "books", on_ready=generation.notify_book_ready
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        worker.start()
        generation.start()
        try:
            yield
        finally:
            generation.stop()
            worker.stop()
            if background_tts is not tts:
                background_tts.stop()
            tts.stop()

    app = FastAPI(title="Sonbook", lifespan=lifespan)
    app.state.data_dir = data_path
    app.state.store = store
    app.state.worker = worker
    app.state.tts = tts
    app.state.background_tts = background_tts
    app.state.generation = generation
    app.state.upload_lock = threading.Lock()
    app.include_router(router)

    assets_dir = web_path / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="接口不存在")
        index = web_path / "index.html"
        if not index.is_file():
            raise HTTPException(
                status_code=404, detail="前端文件还没有构建，请先运行 pnpm --dir web build"
            )
        if path:
            candidate = (web_path / path).resolve()
            try:
                candidate.relative_to(web_path)
            except ValueError as exc:
                raise HTTPException(status_code=404, detail="未找到") from exc
            if candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(index)

    return app
