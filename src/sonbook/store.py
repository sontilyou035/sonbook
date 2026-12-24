from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

_SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    author TEXT,
    source_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('importing', 'ready', 'failed')),
    error TEXT,
    cover_path TEXT,
    cover_media_type TEXT,
    chapter_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chapters (
    book_id TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    title TEXT NOT NULL,
    content_path TEXT NOT NULL,
    paragraph_count INTEGER NOT NULL,
    sentence_count INTEGER NOT NULL,
    PRIMARY KEY (book_id, ordinal)
);

CREATE TABLE IF NOT EXISTS segments (
    cache_key TEXT PRIMARY KEY,
    engine TEXT NOT NULL,
    model TEXT NOT NULL,
    voice TEXT NOT NULL,
    params_json TEXT NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'generating', 'ready', 'failed')),
    audio_path TEXT,
    media_type TEXT,
    duration_ms INTEGER,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS progress (
    book_id TEXT PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
    chapter_ordinal INTEGER NOT NULL,
    sentence_ordinal INTEGER NOT NULL,
    offset_ms INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS generation_state (
    book_id TEXT PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
    paused INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS view_state (
    book_id TEXT PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
    chapter_ordinal INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class Store:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(_SCHEMA)
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(segments)")
            }
            if "attempts" not in columns:
                connection.execute(
                    "ALTER TABLE segments ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0"
                )
            if "next_retry_at" not in columns:
                connection.execute(
                    "ALTER TABLE segments ADD COLUMN next_retry_at TEXT"
                )

    def list_books(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM books ORDER BY created_at, id"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_book(self, book_id: str) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM books WHERE id = ?", (book_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def find_book_by_hash(self, source_hash: str) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM books WHERE source_hash = ?", (source_hash,)
            ).fetchone()
        return dict(row) if row is not None else None

    def list_books_by_status(self, status: str) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM books WHERE status = ? ORDER BY created_at, id", (status,)
            ).fetchall()
        return [dict(row) for row in rows]

    def insert_book(self, book_id: str, title: str, author: str | None, source_hash: str) -> None:
        created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO books (id, title, author, source_hash, status, created_at)
                VALUES (?, ?, ?, ?, 'importing', ?)
                """,
                (book_id, title, author, source_hash, created_at),
            )

    def mark_ready(
        self,
        book_id: str,
        title: str,
        author: str | None,
        cover_path: str | None,
        cover_media_type: str | None,
        chapters: list[dict],
    ) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM chapters WHERE book_id = ?", (book_id,))
            connection.executemany(
                """
                INSERT INTO chapters (
                    book_id, ordinal, title, content_path, paragraph_count, sentence_count
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        book_id,
                        chapter["ordinal"],
                        chapter["title"],
                        chapter["content_path"],
                        chapter["paragraph_count"],
                        chapter["sentence_count"],
                    )
                    for chapter in chapters
                ],
            )
            updated = connection.execute(
                """
                UPDATE books
                SET title = ?, author = ?, status = 'ready', error = NULL,
                    cover_path = ?, cover_media_type = ?, chapter_count = ?
                WHERE id = ?
                """,
                (
                    title,
                    author,
                    cover_path,
                    cover_media_type,
                    len(chapters),
                    book_id,
                ),
            )
            if updated.rowcount == 0:
                raise LookupError(f"book {book_id} disappeared during import")

    def mark_failed(self, book_id: str, error: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM chapters WHERE book_id = ?", (book_id,))
            connection.execute(
                """
                UPDATE books
                SET status = 'failed', error = ?, cover_path = NULL,
                    cover_media_type = NULL, chapter_count = 0
                WHERE id = ?
                """,
                (error, book_id),
            )

    def delete_book(self, book_id: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM books WHERE id = ?", (book_id,))

    def get_progress(self, book_id: str) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM progress WHERE book_id = ?", (book_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def save_progress(
        self,
        book_id: str,
        chapter_ordinal: int,
        sentence_ordinal: int,
        offset_ms: int,
    ) -> dict:
        updated_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO progress (
                    book_id, chapter_ordinal, sentence_ordinal, offset_ms, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(book_id) DO UPDATE SET
                    chapter_ordinal = excluded.chapter_ordinal,
                    sentence_ordinal = excluded.sentence_ordinal,
                    offset_ms = excluded.offset_ms,
                    updated_at = excluded.updated_at
                """,
                (
                    book_id,
                    chapter_ordinal,
                    sentence_ordinal,
                    offset_ms,
                    updated_at,
                ),
            )
            row = connection.execute(
                "SELECT * FROM progress WHERE book_id = ?", (book_id,)
            ).fetchone()
        if row is None:
            raise LookupError(f"progress for book {book_id} disappeared after save")
        return dict(row)

    def list_chapters(self, book_id: str) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM chapters
                WHERE book_id = ?
                ORDER BY ordinal
                """,
                (book_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_chapter(self, book_id: str, ordinal: int) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE book_id = ? AND ordinal = ?",
                (book_id, ordinal),
            ).fetchone()
        return dict(row) if row is not None else None

    def get_segment(self, cache_key: str) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM segments WHERE cache_key = ?", (cache_key,)
            ).fetchone()
        return dict(row) if row is not None else None

    def get_segments(self, cache_keys: list[str]) -> dict[str, dict]:
        """Fetch many segment rows with a bounded number of SQL variables."""

        keys = list(dict.fromkeys(cache_keys))
        if not keys:
            return {}
        rows: dict[str, dict] = {}
        with self._connection() as connection:
            for start in range(0, len(keys), 400):
                chunk = keys[start : start + 400]
                placeholders = ",".join("?" for _ in chunk)
                found = connection.execute(
                    f"SELECT * FROM segments WHERE cache_key IN ({placeholders})",
                    chunk,
                ).fetchall()
                rows.update({row["cache_key"]: dict(row) for row in found})
        return rows

    def list_progress(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM progress ORDER BY updated_at DESC, book_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def save_view_state(self, book_id: str, chapter_ordinal: int) -> dict:
        updated_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO view_state (book_id, chapter_ordinal, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(book_id) DO UPDATE SET
                    chapter_ordinal = excluded.chapter_ordinal,
                    updated_at = excluded.updated_at
                """,
                (book_id, chapter_ordinal, updated_at),
            )
            row = connection.execute(
                "SELECT * FROM view_state WHERE book_id = ?", (book_id,)
            ).fetchone()
        if row is None:
            raise LookupError(f"view state for book {book_id} disappeared after save")
        return dict(row)

    def list_view_states(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM view_state ORDER BY updated_at DESC, book_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def is_generation_paused(self, book_id: str) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT paused FROM generation_state WHERE book_id = ?",
                (book_id,),
            ).fetchone()
        return bool(row["paused"]) if row is not None else False

    def list_paused_generation_books(self) -> list[str]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT book_id FROM generation_state WHERE paused = 1"
            ).fetchall()
        return [row["book_id"] for row in rows]

    def set_generation_paused(self, book_id: str, paused: bool) -> None:
        updated_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO generation_state (book_id, paused, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(book_id) DO UPDATE SET
                    paused = excluded.paused,
                    updated_at = excluded.updated_at
                """,
                (book_id, 1 if paused else 0, updated_at),
            )

    def mark_segment_ready(
        self,
        *,
        cache_key: str,
        engine: str,
        model: str,
        voice: str,
        params_json: str,
        text: str,
        audio_path: str,
        media_type: str,
        duration_ms: int,
    ) -> None:
        updated_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO segments (
                    cache_key, engine, model, voice, params_json, text, status,
                    audio_path, media_type, duration_ms, error, attempts,
                    next_retry_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?, ?, ?, NULL, 0, NULL, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    engine = excluded.engine,
                    model = excluded.model,
                    voice = excluded.voice,
                    params_json = excluded.params_json,
                    text = excluded.text,
                    status = 'ready',
                    audio_path = excluded.audio_path,
                    media_type = excluded.media_type,
                    duration_ms = excluded.duration_ms,
                    error = NULL,
                    attempts = 0,
                    next_retry_at = NULL,
                    updated_at = excluded.updated_at
                """,
                (
                    cache_key,
                    engine,
                    model,
                    voice,
                    params_json,
                    text,
                    audio_path,
                    media_type,
                    duration_ms,
                    updated_at,
                ),
            )

    def mark_segment_failed(
        self,
        *,
        cache_key: str,
        engine: str,
        model: str,
        voice: str,
        params_json: str,
        text: str,
        error: str,
    ) -> None:
        updated_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._connection() as connection:
            existing = connection.execute(
                "SELECT attempts FROM segments WHERE cache_key = ?", (cache_key,)
            ).fetchone()
            attempts = (existing["attempts"] if existing is not None else 0) + 1
            delay_ms = min(60000, 1000 * (2 ** max(0, attempts - 1)))
            next_retry_at = (
                datetime.now(timezone.utc) + timedelta(milliseconds=delay_ms)
            ).isoformat(timespec="microseconds")
            connection.execute(
                """
                INSERT INTO segments (
                    cache_key, engine, model, voice, params_json, text, status,
                    audio_path, media_type, duration_ms, error, attempts,
                    next_retry_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'failed', NULL, NULL, NULL, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    engine = excluded.engine,
                    model = excluded.model,
                    voice = excluded.voice,
                    params_json = excluded.params_json,
                    text = excluded.text,
                    status = 'failed',
                    audio_path = NULL,
                    media_type = NULL,
                    duration_ms = NULL,
                    error = excluded.error,
                    attempts = excluded.attempts,
                    next_retry_at = excluded.next_retry_at,
                    updated_at = excluded.updated_at
                """,
                (
                    cache_key,
                    engine,
                    model,
                    voice,
                    params_json,
                    text,
                    error,
                    attempts,
                    next_retry_at,
                    updated_at,
                ),
            )
