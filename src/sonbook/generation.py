"""Background pre-generation of a book's ungenerated sentences.

The queue is derived from the immutable chapter content plus the persisted
segment cache: every sentence segment that is not ``ready`` is pending work,
so the queue survives a restart without a separate job table. Pause state and
failure retry times live in SQLite as well.

Ordering is computed on every pick: the chapter currently viewed or listened
to first (the viewer's selected chapter when present, otherwise the saved
progress row), then later chapters of that book, then its earlier chapters,
then the other books by activity recency. The viewed-chapter hint is stored
separately from listening progress so opening a chapter never moves the
resume position. Background synthesis runs at ``SynthesisPriority.BACKGROUND``
so a user click or client prefetch never waits for the backlog.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .content import chapter_sentences, plan_sentence_pieces
from .speech_text import has_speakable_text
from .tts import (
    SynthesisCancelled,
    SynthesisError,
    SynthesisPriority,
    TtsService,
    normalize_text,
    segment_cache_key,
)

logger = logging.getLogger("sonbook.generation")


@dataclass(frozen=True)
class PlannedSegment:
    cache_key: str
    book_id: str
    chapter_ordinal: int
    sentence_ordinal: int
    text: str


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class GenerationService:
    """Schedules background synthesis and exposes per-book generation state."""

    def __init__(
        self,
        store,
        data_dir: Path,
        tts: TtsService,
        *,
        enabled: bool = True,
    ) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self.tts = tts
        self.enabled = enabled
        self._condition = threading.Condition()
        self._plans: dict[str, tuple[PlannedSegment, ...]] = {}
        self._paused: set[str] = set()
        self._stopping = False
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Lifecycle and wake-ups
    # ------------------------------------------------------------------

    def start(self) -> None:
        with self._condition:
            self._paused = set(self.store.list_paused_generation_books())
            self._stopping = False
        if not self.enabled:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run, name="sonbook-generation", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        with self._condition:
            self._stopping = True
            self._condition.notify_all()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
            if thread.is_alive():
                logger.warning("background generation worker did not stop in time")

    def notify(self) -> None:
        with self._condition:
            self._condition.notify_all()

    def notify_book_ready(self, book_id: str) -> None:
        with self._condition:
            self._plans.pop(book_id, None)
            self._condition.notify_all()

    def forget_book(self, book_id: str) -> None:
        with self._condition:
            self._plans.pop(book_id, None)
            self._paused.discard(book_id)
            self._condition.notify_all()

    def pause(self, book_id: str) -> None:
        self.store.set_generation_paused(book_id, True)
        with self._condition:
            self._paused.add(book_id)
            self._condition.notify_all()

    def resume(self, book_id: str) -> None:
        self.store.set_generation_paused(book_id, False)
        with self._condition:
            self._paused.discard(book_id)
            self._condition.notify_all()

    # ------------------------------------------------------------------
    # Public status
    # ------------------------------------------------------------------

    def status(self, book_id: str) -> dict:
        plan = self._plan(book_id)
        statuses = self.store.get_segments([entry.cache_key for entry in plan])
        groups: dict[tuple[int, int], list[str]] = {}
        for entry in plan:
            groups.setdefault(
                (entry.chapter_ordinal, entry.sentence_ordinal), []
            ).append(entry.cache_key)

        generated = 0
        failed = 0
        pending = 0
        for keys in groups.values():
            segment_statuses = [
                statuses.get(key, {}).get("status") for key in keys
            ]
            if all(value == "ready" for value in segment_statuses):
                generated += 1
            elif any(value == "failed" for value in segment_statuses):
                failed += 1
            else:
                pending += 1

        last_error: str | None = None
        last_error_at: datetime | None = None
        for segment in statuses.values():
            if segment.get("status") != "failed":
                continue
            updated = _parse_timestamp(segment.get("updated_at"))
            if last_error_at is None or (
                updated is not None and updated > last_error_at
            ):
                last_error_at = updated
                last_error = segment.get("error")

        total = len(groups)
        paused = self.store.is_generation_paused(book_id) or not self.enabled
        if generated == total:
            state = "completed"
        elif paused:
            state = "paused"
        else:
            state = "generating"
        return {
            "bookId": book_id,
            "status": state,
            "paused": paused,
            "total": total,
            "generated": generated,
            "failed": failed,
            "pending": pending,
            "lastError": last_error,
        }

    # ------------------------------------------------------------------
    # Planning
    # ------------------------------------------------------------------

    def _plan(self, book_id: str) -> tuple[PlannedSegment, ...]:
        with self._condition:
            cached = self._plans.get(book_id)
        if cached is not None:
            return cached
        built = self._build_plan(book_id)
        with self._condition:
            return self._plans.setdefault(book_id, built)

    def _build_plan(self, book_id: str) -> tuple[PlannedSegment, ...]:
        entries: list[PlannedSegment] = []
        for chapter in self.store.list_chapters(book_id):
            content_path = self.data_dir / chapter["content_path"]
            try:
                content = json.loads(content_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                logger.exception(
                    "Cannot read chapter %s of book %s while planning generation",
                    chapter["ordinal"],
                    book_id,
                )
                continue
            sentences = chapter_sentences(content)
            for index, sentence in enumerate(sentences):
                text = sentence.get("text", "")
                pieces = plan_sentence_pieces(text, split_long=index == 0)
                for piece in pieces:
                    normalized = normalize_text(piece)
                    if not normalized or not has_speakable_text(normalized):
                        continue
                    cache_key = segment_cache_key(
                        self.tts.identity, normalized
                    )
                    entries.append(
                        PlannedSegment(
                            cache_key=cache_key,
                            book_id=book_id,
                            chapter_ordinal=chapter["ordinal"],
                            sentence_ordinal=sentence["ordinal"],
                            text=normalized,
                        )
                    )
        return tuple(entries)

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _cancelled(self, book_id: str) -> bool:
        with self._condition:
            return (
                self._stopping
                or not self.enabled
                or book_id in self._paused
            )

    def _ordered_books(
        self,
        progress_by_book: dict[str, dict],
        view_by_book: dict[str, dict],
    ) -> list[dict]:
        ready = [
            book
            for book in self.store.list_books()
            if book["status"] == "ready"
        ]

        def activity_at(book_id: str) -> str | None:
            stamps = [
                row["updated_at"]
                for row in (
                    progress_by_book.get(book_id),
                    view_by_book.get(book_id),
                )
                if row is not None
            ]
            return max(stamps) if stamps else None

        with_activity = [
            book for book in ready if activity_at(book["id"]) is not None
        ]
        without_activity = [
            book for book in ready if activity_at(book["id"]) is None
        ]
        with_activity.sort(
            key=lambda book: activity_at(book["id"]),
            reverse=True,
        )
        without_activity.sort(
            key=lambda book: book["created_at"], reverse=True
        )
        return with_activity + without_activity

    def _ordered_plan(
        self,
        plan: tuple[PlannedSegment, ...],
        progress: dict | None,
        viewed_chapter: int | None,
    ) -> list[PlannedSegment]:
        by_chapter: dict[int, list[PlannedSegment]] = {}
        for entry in plan:
            by_chapter.setdefault(entry.chapter_ordinal, []).append(entry)
        if not by_chapter:
            return []

        if viewed_chapter is not None:
            current_chapter = viewed_chapter
        elif progress is not None:
            current_chapter = progress["chapter_ordinal"]
        else:
            current_chapter = 0
        chapter_ordinals = sorted(by_chapter)
        if current_chapter in by_chapter:
            later = [c for c in chapter_ordinals if c > current_chapter]
            earlier = [
                c for c in reversed(chapter_ordinals) if c < current_chapter
            ]
            chapter_order = [current_chapter, *later, *earlier]
        else:
            chapter_order = [
                *[c for c in chapter_ordinals if c >= current_chapter],
                *[c for c in reversed(chapter_ordinals) if c < current_chapter],
            ]

        ordered: list[PlannedSegment] = []
        for ordinal in chapter_order:
            entries = by_chapter[ordinal]
            if (
                progress is not None
                and progress["chapter_ordinal"] == ordinal
                and progress.get("sentence_ordinal") is not None
            ):
                split = progress["sentence_ordinal"]
                entries = [
                    entry
                    for entry in entries
                    if entry.sentence_ordinal >= split
                ] + [
                    entry
                    for entry in entries
                    if entry.sentence_ordinal < split
                ]
            ordered.extend(entries)
        return ordered

    def _select(self) -> tuple[PlannedSegment | None, datetime | None]:
        progress_by_book = {
            row["book_id"]: row for row in self.store.list_progress()
        }
        view_by_book = {
            row["book_id"]: row for row in self.store.list_view_states()
        }
        now = datetime.now(timezone.utc)
        next_retry: datetime | None = None
        with self._condition:
            paused = set(self._paused)
        for book in self._ordered_books(progress_by_book, view_by_book):
            if book["id"] in paused:
                continue
            plan = self._plan(book["id"])
            if not plan:
                continue
            statuses = self.store.get_segments(
                [entry.cache_key for entry in plan]
            )
            viewed = view_by_book.get(book["id"])
            viewed_chapter = (
                viewed["chapter_ordinal"] if viewed is not None else None
            )
            for entry in self._ordered_plan(
                plan, progress_by_book.get(book["id"]), viewed_chapter
            ):
                segment = statuses.get(entry.cache_key)
                if segment is not None and segment["status"] == "ready":
                    continue
                if segment is not None and segment["status"] == "failed":
                    retry_at = _parse_timestamp(segment.get("next_retry_at"))
                    if retry_at is not None and retry_at > now:
                        if next_retry is None or retry_at < next_retry:
                            next_retry = retry_at
                        continue
                return entry, None
        return None, next_retry

    def _run(self) -> None:
        while True:
            with self._condition:
                if self._stopping:
                    return
            candidate, next_retry = self._select()
            if candidate is None:
                timeout = 5.0
                if next_retry is not None:
                    remaining = (
                        next_retry - datetime.now(timezone.utc)
                    ).total_seconds()
                    timeout = max(0.05, min(timeout, remaining))
                with self._condition:
                    if not self._stopping:
                        self._condition.wait(timeout)
                continue

            try:
                self.tts.synthesize_sentence(
                    candidate.text,
                    priority=SynthesisPriority.BACKGROUND,
                    should_cancel=(
                        lambda book_id=candidate.book_id: self._cancelled(
                            book_id
                        )
                    ),
                )
            except SynthesisCancelled:
                continue
            except SynthesisError:
                # TtsService already recorded the failed segment and its next
                # retry time; continue with the rest of the queue meanwhile.
                continue
            except Exception:
                logger.exception(
                    "Unexpected error while pre-generating a sentence"
                )
                with self._condition:
                    if self._stopping:
                        return
                    self._condition.wait(1.0)
