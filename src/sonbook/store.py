from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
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
