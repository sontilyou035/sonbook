from __future__ import annotations

import json
import logging
import queue
import shutil
import threading
from pathlib import Path
from typing import Callable

from .epub import EpubError, ParsedBook, cover_extension, parse_epub
from .store import Store

logger = logging.getLogger("sonbook.importer")


class ImportWorker:
    """A single in-process worker that turns uploaded EPUBs into chapters."""

    def __init__(
        self,
        store: Store,
        books_root: Path,
        on_ready: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self.books_root = Path(books_root)
        self.on_ready = on_ready
        self.queue: queue.Queue[str | None] = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        for book in self.store.list_books_by_status("importing"):
            self.queue.put(book["id"])
        self._thread = threading.Thread(
            target=self._run, name="sonbook-import", daemon=True
        )
        self._thread.start()

    def enqueue(self, book_id: str) -> None:
        self.queue.put(book_id)

    def stop(self) -> None:
        self._stop_event.set()
        self.queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while True:
            book_id = self.queue.get()
            try:
                if book_id is None or self._stop_event.is_set():
                    break
                try:
                    self._process(book_id)
                except Exception:
                    logger.exception("Unexpected error while importing book %s", book_id)
            finally:
                self.queue.task_done()

    def _process(self, book_id: str) -> None:
        book = self.store.get_book(book_id)
        if book is None or book["status"] != "importing":
            return
        book_dir = self.books_root / book_id
        source_path = book_dir / "source.epub"
        if not source_path.is_file():
            self._fail(book_id, book_dir, "导入失败：找不到原始的 EPUB 文件")
            return
        try:
            parsed = parse_epub(source_path.read_bytes(), book_id, book["title"])
            self._store_parsed(book_id, book_dir, parsed)
        except EpubError as exc:
            self._fail(book_id, book_dir, str(exc))
        except Exception:
            logger.exception("Failed to import book %s", book_id)
            self._fail(
                book_id,
                book_dir,
                "导入失败：解析 EPUB 时发生错误，文件可能已损坏或不受支持",
            )

    def _store_parsed(self, book_id: str, book_dir: Path, parsed: ParsedBook) -> None:
        chapters_dir = book_dir / "chapters"
        if chapters_dir.exists():
            shutil.rmtree(chapters_dir)
        chapters_dir.mkdir(parents=True)

        chapter_rows = []
        for chapter in parsed.chapters:
            content_path = book_dir / "chapters" / f"{chapter.ordinal}.json"
            content_path.write_text(
                json.dumps(chapter.to_dict(), ensure_ascii=False), encoding="utf-8"
            )
            chapter_rows.append(
                {
                    "ordinal": chapter.ordinal,
                    "title": chapter.title,
                    "content_path": (
                        f"books/{book_id}/chapters/{chapter.ordinal}.json"
                    ),
                    "paragraph_count": len(chapter.paragraphs),
                    "sentence_count": chapter.sentence_count,
                }
            )

        images_dir = book_dir / "images"
        if images_dir.exists():
            shutil.rmtree(images_dir)
        if parsed.images:
            images_dir.mkdir(parents=True)
            for image in parsed.images:
                (images_dir / image.asset).write_bytes(image.data)

        for stale in book_dir.glob("cover.*"):
            stale.unlink()
        cover_path = None
        cover_media_type = None
        if parsed.cover is not None:
            extension = cover_extension(parsed.cover.media_type, parsed.cover.href)
            cover_name = f"cover{extension}"
            (book_dir / cover_name).write_bytes(parsed.cover.data)
            cover_path = f"books/{book_id}/{cover_name}"
            cover_media_type = parsed.cover.media_type

        self.store.mark_ready(
            book_id=book_id,
            title=parsed.title,
            author=parsed.author,
            cover_path=cover_path,
            cover_media_type=cover_media_type,
            chapters=chapter_rows,
        )
        if self.on_ready is not None:
            self.on_ready(book_id)

    def _fail(self, book_id: str, book_dir: Path, message: str) -> None:
        shutil.rmtree(book_dir / "chapters", ignore_errors=True)
        shutil.rmtree(book_dir / "images", ignore_errors=True)
        for stale in book_dir.glob("cover.*"):
            stale.unlink()
        self.store.mark_failed(book_id, message)
