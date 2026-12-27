from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import shutil
import threading
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .audio import AUDIO_MEDIA_TYPE
from .content import chapter_sentences
from .epub import EpubError, EpubInfo, inspect_epub
from .importer import ImportWorker
from .playback import PlaybackOffsetError, build_playback_block
from .store import Store
from .tts import (
    CACHE_KEY_PATTERN,
    SynthesisError,
    parse_synthesis_priority,
)

router = APIRouter(prefix="/api")
_IMAGE_NAME = re.compile(r"^[0-9a-f]{64}\.[a-z0-9]+$")


def _store(request: Request) -> Store:
    return request.app.state.store


class ProgressUpdate(BaseModel):
    chapterOrdinal: int = Field(ge=0)
    sentenceOrdinal: int = Field(ge=0)
    offsetMs: int = Field(ge=0)


class ChapterViewUpdate(BaseModel):
    chapterOrdinal: int = Field(ge=0)


def _progress_public(store: Store, book_id: str) -> dict:
    row = store.get_progress(book_id)
    if row is None:
        return {
            "bookId": book_id,
            "chapterOrdinal": None,
            "chapterTitle": None,
            "sentenceOrdinal": None,
            "offsetMs": None,
            "updatedAt": None,
        }
    chapter = store.get_chapter(book_id, row["chapter_ordinal"])
    return {
        "bookId": book_id,
        "chapterOrdinal": row["chapter_ordinal"],
        "chapterTitle": chapter["title"] if chapter is not None else None,
        "sentenceOrdinal": row["sentence_ordinal"],
        "offsetMs": row["offset_ms"],
        "updatedAt": row["updated_at"],
    }


def _book_public(store: Store, book: dict) -> dict:
    cover_url = f"/api/books/{book['id']}/cover" if book["cover_path"] else None
    return {
        "id": book["id"],
        "title": book["title"],
        "author": book["author"],
        "coverUrl": cover_url,
        "status": book["status"],
        "error": book["error"],
        "chapterCount": book["chapter_count"],
        "progress": _progress_public(store, book["id"]),
    }


def _get_book_or_404(store: Store, book_id: str) -> dict:
    book = store.get_book(book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="找不到这本书")
    return book


def _get_ready_book_or_409(store: Store, book_id: str) -> dict:
    book = _get_book_or_404(store, book_id)
    if book["status"] == "importing":
        raise HTTPException(status_code=409, detail="这本书还在准备中，请稍后再试")
    if book["status"] == "failed":
        raise HTTPException(status_code=409, detail=f"这本书导入失败：{book['error']}")
    return book


def _chapter_blocks(content: dict, book_id: str) -> list[dict]:
    paragraphs = content.get("paragraphs", [])
    stored_blocks = content.get("blocks")
    if not stored_blocks:
        stored_blocks = [
            {"type": "paragraph", "paragraphOrdinal": paragraph["ordinal"]}
            for paragraph in paragraphs
        ]
    blocks: list[dict] = []
    for block in stored_blocks:
        if block.get("type") == "image":
            asset = block.get("asset")
            if not asset:
                continue
            blocks.append(
                {
                    "type": "image",
                    "src": f"/api/books/{book_id}/images/{asset}",
                    "alt": block.get("alt", ""),
                    "mediaType": block.get("mediaType", "application/octet-stream"),
                }
            )
        elif block.get("type") == "paragraph":
            blocks.append(
                {"type": "paragraph", "paragraphOrdinal": block.get("paragraphOrdinal")}
            )
    return blocks


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/books")
def list_books(request: Request) -> dict:
    store = _store(request)
    return {"books": [_book_public(store, book) for book in store.list_books()]}


@router.get("/books/{book_id}")
def get_book(request: Request, book_id: str) -> dict:
    store = _store(request)
    return _book_public(store, _get_book_or_404(store, book_id))


@router.get("/books/{book_id}/progress")
def get_progress(request: Request, book_id: str) -> dict:
    store = _store(request)
    _get_book_or_404(store, book_id)
    return _progress_public(store, book_id)


@router.put("/books/{book_id}/progress")
def put_progress(
    request: Request, book_id: str, update: ProgressUpdate
) -> dict:
    store = _store(request)
    book = _get_book_or_404(store, book_id)
    _chapter, content = _read_chapter(request, store, book, update.chapterOrdinal)
    sentence_ordinals = {
        sentence.get("ordinal") for sentence in chapter_sentences(content)
    }
    if update.sentenceOrdinal not in sentence_ordinals:
        raise HTTPException(status_code=404, detail="找不到这个句子")
    store.save_progress(
        book_id,
        update.chapterOrdinal,
        update.sentenceOrdinal,
        update.offsetMs,
    )
    # The background queue prioritizes the chapter being listened to; a new
    # saved position can change which chapter that is.
    request.app.state.generation.notify()
    return _progress_public(store, book_id)


@router.put("/books/{book_id}/view")
def put_chapter_view(
    request: Request, book_id: str, update: ChapterViewUpdate
) -> dict:
    store = _store(request)
    book = _get_book_or_404(store, book_id)
    _read_chapter(request, store, book, update.chapterOrdinal)
    view = store.save_view_state(book_id, update.chapterOrdinal)
    # The background queue prioritizes the chapter on screen, which is not
    # necessarily the chapter in the saved listening position.
    request.app.state.generation.notify()
    return {
        "bookId": book_id,
        "chapterOrdinal": view["chapter_ordinal"],
        "updatedAt": view["updated_at"],
    }


@router.get("/books/{book_id}/generation")
def get_generation(request: Request, book_id: str) -> dict:
    store = _store(request)
    _get_ready_book_or_409(store, book_id)
    return request.app.state.generation.status(book_id)


@router.post("/books/{book_id}/generation/pause")
def pause_generation(request: Request, book_id: str) -> dict:
    store = _store(request)
    _get_ready_book_or_409(store, book_id)
    request.app.state.generation.pause(book_id)
    return request.app.state.generation.status(book_id)


@router.post("/books/{book_id}/generation/resume")
def resume_generation(request: Request, book_id: str) -> dict:
    store = _store(request)
    _get_ready_book_or_409(store, book_id)
    request.app.state.generation.resume(book_id)
    return request.app.state.generation.status(book_id)


@router.post("/books")
async def upload_book(request: Request, file: UploadFile = File(...)) -> JSONResponse:
    filename = file.filename or ""
    if not filename.lower().endswith(".epub"):
        raise HTTPException(status_code=415, detail="只支持 EPUB 文件（.epub）")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件是空的，无法导入")

    fallback_title = Path(filename).stem.strip() or "未命名书籍"
    try:
        info = await run_in_threadpool(inspect_epub, data, fallback_title)
    except EpubError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    state = request.app.state
    try:
        public, status_code = await run_in_threadpool(
            _register_upload,
            state.store,
            state.worker,
            state.data_dir,
            state.upload_lock,
            data,
            info,
            state.generation,
        )
    except OSError as exc:
        raise HTTPException(status_code=500, detail="无法保存上传的文件") from exc
    return JSONResponse(content=public, status_code=status_code)


def _register_upload(
    store: Store,
    worker: ImportWorker,
    data_dir: Path,
    upload_lock: threading.Lock,
    data: bytes,
    info: EpubInfo,
    generation,
) -> tuple[dict, int]:
    digest = hashlib.sha256(data).hexdigest()
    with upload_lock:
        existing = store.find_book_by_hash(digest)
        if existing is not None and existing["status"] != "failed":
            return _book_public(store, existing), 200
        if existing is not None:
            store.delete_book(existing["id"])
            shutil.rmtree(data_dir / "books" / existing["id"], ignore_errors=True)
            generation.forget_book(existing["id"])

        book_id = digest[:16]
        book_dir = data_dir / "books" / book_id
        shutil.rmtree(book_dir, ignore_errors=True)
        book_dir.mkdir(parents=True, exist_ok=True)
        (book_dir / "source.epub").write_bytes(data)
        store.insert_book(book_id, info.title, info.author, digest)
        book = store.get_book(book_id)
        assert book is not None
        public = _book_public(store, book)
    worker.enqueue(book_id)
    return public, 201


@router.get("/books/{book_id}/cover")
def get_cover(request: Request, book_id: str) -> FileResponse:
    store = _store(request)
    book = _get_book_or_404(store, book_id)
    if not book["cover_path"]:
        raise HTTPException(status_code=404, detail="这本书没有封面")
    cover_path = request.app.state.data_dir / book["cover_path"]
    if not cover_path.is_file():
        raise HTTPException(status_code=404, detail="封面文件不存在")
    return FileResponse(
        cover_path, media_type=book["cover_media_type"] or "application/octet-stream"
    )


@router.get("/books/{book_id}/images/{name}")
def get_image(request: Request, book_id: str, name: str) -> FileResponse:
    store = _store(request)
    _get_book_or_404(store, book_id)
    if not _IMAGE_NAME.fullmatch(name):
        raise HTTPException(status_code=404, detail="找不到这张插图")
    image_path = request.app.state.data_dir / "books" / book_id / "images" / name
    if not image_path.is_file():
        raise HTTPException(status_code=404, detail="插图文件不存在")
    media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return FileResponse(image_path, media_type=media_type)


@router.get("/books/{book_id}/chapters")
def list_chapters(request: Request, book_id: str) -> dict:
    store = _store(request)
    _get_book_or_404(store, book_id)
    return {
        "chapters": [
            {
                "ordinal": chapter["ordinal"],
                "title": chapter["title"],
                "paragraphCount": chapter["paragraph_count"],
                "sentenceCount": chapter["sentence_count"],
            }
            for chapter in store.list_chapters(book_id)
        ]
    }


@router.get("/books/{book_id}/chapters/{ordinal}")
def get_chapter(request: Request, book_id: str, ordinal: int) -> dict:
    store = _store(request)
    book = _get_book_or_404(store, book_id)
    chapter, content = _read_chapter(request, store, book, ordinal)
    return {
        "bookId": book_id,
        "ordinal": chapter["ordinal"],
        "title": content.get("title", chapter["title"]),
        "paragraphs": content.get("paragraphs", []),
        "blocks": _chapter_blocks(content, book_id),
    }


@router.get("/books/{book_id}/chapters/{ordinal}/animation")
def get_chapter_animation(
    request: Request, book_id: str, ordinal: int
) -> HTMLResponse:
    store = _store(request)
    book = _get_book_or_404(store, book_id)
    _read_chapter(request, store, book, ordinal)
    animation_path = (
        request.app.state.data_dir / "animations" / book_id / f"{ordinal}.html"
    )
    if not animation_path.is_file():
        raise HTTPException(status_code=404, detail="这一章还没有动画")
    return HTMLResponse(
        content=animation_path.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store"},
    )


def _read_chapter(
    request: Request, store: Store, book: dict, ordinal: int
) -> tuple[dict, dict]:
    chapter = store.get_chapter(book["id"], ordinal)
    if chapter is None:
        if book["status"] == "importing":
            raise HTTPException(status_code=409, detail="这本书还在准备中，请稍后再试")
        if book["status"] == "failed":
            raise HTTPException(status_code=409, detail=f"这本书导入失败：{book['error']}")
        raise HTTPException(status_code=404, detail="找不到这一章")
    content_path = request.app.state.data_dir / chapter["content_path"]
    try:
        content = json.loads(content_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail="章节内容损坏，无法读取") from exc
    return chapter, content


@router.get("/books/{book_id}/chapters/{ordinal}/playback")
def get_playback(
    request: Request,
    book_id: str,
    ordinal: int,
    from_sentence: int = Query(0, alias="from", ge=0),
    max_ms: int | None = Query(None, alias="maxMs", ge=1),
    offset_ms: int = Query(0, alias="offsetMs", ge=0),
    priority_name: str = Query("user", alias="priority"),
) -> dict:
    store = _store(request)
    book = _get_book_or_404(store, book_id)
    _chapter, content = _read_chapter(request, store, book, ordinal)
    sentences = chapter_sentences(content)
    index = next(
        (
            position
            for position, sentence in enumerate(sentences)
            if sentence.get("ordinal") == from_sentence
        ),
        None,
    )
    if index is None:
        raise HTTPException(status_code=404, detail="找不到这个句子")

    next_chapter = next(
        (
            chapter["ordinal"]
            for chapter in store.list_chapters(book_id)
            if chapter["ordinal"] > ordinal
        ),
        None,
    )
    try:
        priority = parse_synthesis_priority(priority_name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        block = build_playback_block(
            request.app.state.tts,
            request.app.state.data_dir,
            sentences,
            index,
            max_ms=max_ms,
            offset_ms=offset_ms,
            next_chapter_ordinal=next_chapter,
            priority=priority,
        )
    except PlaybackOffsetError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SynthesisError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "bookId": book_id,
        "chapterOrdinal": ordinal,
        **block,
    }


@router.get("/audio/{cache_key}")
def get_audio(request: Request, cache_key: str) -> FileResponse:
    if CACHE_KEY_PATTERN.fullmatch(cache_key) is None:
        raise HTTPException(status_code=404, detail="找不到这段音频")
    segment = _store(request).get_segment(cache_key)
    if (
        segment is None
        or segment["status"] != "ready"
        or not segment["audio_path"]
    ):
        raise HTTPException(status_code=404, detail="找不到这段音频")
    audio_path = request.app.state.data_dir / segment["audio_path"]
    if not audio_path.is_file():
        raise HTTPException(status_code=404, detail="找不到这段音频")
    return FileResponse(
        audio_path,
        media_type=segment["media_type"] or AUDIO_MEDIA_TYPE,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/blocks/{block_key}")
def get_block(request: Request, block_key: str) -> FileResponse:
    if CACHE_KEY_PATTERN.fullmatch(block_key) is None:
        raise HTTPException(status_code=404, detail="找不到这个播放块")
    block_path = (
        request.app.state.data_dir
        / "blocks"
        / block_key[:2]
        / f"{block_key}.wav"
    )
    if not block_path.is_file():
        raise HTTPException(status_code=404, detail="找不到这个播放块")
    return FileResponse(
        block_path,
        media_type=AUDIO_MEDIA_TYPE,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
