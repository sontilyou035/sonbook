"""Turn consecutive sentence segments into playback blocks.

A block carries the audio for one or more sentences, a block-relative
timeline, and the cursor where playback should continue. The first block of a
request is deliberately small (the target sentence, or the leading comma
clause of the chapter's long first sentence) so playback can start quickly;
follow-up blocks use ``maxMs`` to pack several sentences together.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path

from .audio import (
    AAC_BITRATE,
    AAC_CHANNELS,
    AAC_CODEC,
    AAC_CONTAINER,
    AAC_MEDIA_TYPE,
    AAC_SAMPLE_RATE,
    AudioProcessingError,
    concat_to_aac,
)
from .tts import (
    SegmentAudio,
    SynthesisError,
    SynthesisPriority,
    TtsService,
)

MAX_FIRST_PIECE_CHARS = 32
DEFAULT_BLOCK_MAX_MS = 60000
_CLAUSE_PUNCTUATION = "，,"
_BLOCK_BUILD_LOCK = threading.Lock()


class PlaybackOffsetError(ValueError):
    """The requested sentence-internal offset is outside the sentence."""


def split_sentence_pieces(text: str) -> list[str]:
    """Split a long sentence at its first comma.

    Both pieces keep the sentence's identity; the timeline still highlights
    the whole sentence. Short sentences, and long ones without a comma, stay
    as a single piece.
    """

    normalized = text.strip()
    if not normalized:
        return []
    if len(normalized) <= MAX_FIRST_PIECE_CHARS:
        return [normalized]
    for index, character in enumerate(normalized):
        if character not in _CLAUSE_PUNCTUATION:
            continue
        if index == 0 or index == len(normalized) - 1:
            continue
        prefix = normalized[: index + 1].strip()
        suffix = normalized[index + 1 :].strip()
        if prefix and suffix:
            return [prefix, suffix]
    return [normalized]


@dataclass
class _Entry:
    sentence_ordinal: int
    segment: SegmentAudio
    start_ms: int = 0
    duration_ms: int | None = None

    @property
    def length_ms(self) -> int:
        return self.duration_ms if self.duration_ms is not None else self.segment.duration_ms


def _block_cache_key(entries: list[_Entry]) -> str:
    payload = {
        "segments": [
            {
                "key": entry.segment.cache_key,
                "startMs": entry.start_ms,
                "durationMs": entry.length_ms,
            }
            for entry in entries
        ],
        "encoding": {
            "container": AAC_CONTAINER,
            "codec": AAC_CODEC,
            "bitrate": AAC_BITRATE,
            "sample_rate": AAC_SAMPLE_RATE,
            "channels": AAC_CHANNELS,
        },
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _ensure_block_file(data_dir: Path, entries: list[_Entry]) -> str:
    block_key = _block_cache_key(entries)
    target = data_dir / "blocks" / block_key[:2] / f"{block_key}.m4a"
    if target.is_file():
        return block_key
    with _BLOCK_BUILD_LOCK:
        if target.is_file():
            return block_key
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            audio = concat_to_aac(
                [
                    (entry.segment.path, entry.start_ms, entry.length_ms)
                    for entry in entries
                ]
            )
        except AudioProcessingError as exc:
            raise SynthesisError(f"朗读失败：音频拼接失败：{exc}") from exc
        temporary = target.with_name(target.name + ".tmp")
        temporary.write_bytes(audio)
        temporary.replace(target)
    return block_key


def _sentence_piece_texts(sentence: dict, *, split_long: bool) -> list[str]:
    text = sentence.get("text", "")
    if split_long:
        pieces = split_sentence_pieces(text)
    else:
        stripped = text.strip()
        pieces = [stripped] if stripped else []
    if not pieces:
        raise SynthesisError("朗读失败：这一句没有可朗读的文字")
    return pieces


def _sentence_pieces(
    tts: TtsService,
    sentence: dict,
    *,
    split_long: bool,
    priority: SynthesisPriority,
) -> list[tuple[str, SegmentAudio]]:
    pieces = _sentence_piece_texts(sentence, split_long=split_long)
    return [
        (piece, tts.synthesize_sentence(piece, priority=priority))
        for piece in pieces
    ]


def _entries_from_offset(
    sentence_ordinal: int,
    pieces: list[tuple[str, SegmentAudio]],
    offset_ms: int,
) -> list[_Entry]:
    """All remaining slices of a sentence starting at ``offset_ms``."""

    entries: list[_Entry] = []
    cursor_ms = 0
    for _text, segment in pieces:
        piece_end = cursor_ms + segment.duration_ms
        if offset_ms >= piece_end:
            cursor_ms = piece_end
            continue
        start_in_piece = max(0, offset_ms - cursor_ms)
        remaining = segment.duration_ms - start_in_piece
        entries.append(
            _Entry(
                sentence_ordinal=sentence_ordinal,
                segment=segment,
                start_ms=start_in_piece,
                duration_ms=remaining,
            )
        )
        cursor_ms = piece_end
    return entries


def _first_entry_for_offset(
    tts: TtsService,
    sentence_ordinal: int,
    piece_texts: list[str],
    offset_ms: int,
    priority: SynthesisPriority,
) -> tuple[_Entry, bool]:
    """Synthesize only up to the first slice needed for a first block.

    Returns the slice and whether more pieces of the sentence remain after it.
    For the normal first block (``offset_ms == 0``) only the leading piece is
    synthesized; the remainder is left for the follow-up block.
    """

    if offset_ms < 0:
        raise PlaybackOffsetError("请求的句内位置超出了这一句")
    cursor_ms = 0
    for index, text in enumerate(piece_texts):
        segment = tts.synthesize_sentence(text, priority=priority)
        piece_end = cursor_ms + segment.duration_ms
        if offset_ms < piece_end:
            start_in_piece = max(0, offset_ms - cursor_ms)
            entry = _Entry(
                sentence_ordinal=sentence_ordinal,
                segment=segment,
                start_ms=start_in_piece,
                duration_ms=segment.duration_ms - start_in_piece,
            )
            return entry, index + 1 < len(piece_texts)
        cursor_ms = piece_end
    raise PlaybackOffsetError("请求的句内位置超出了这一句")


def _sentence_duration(pieces: list[tuple[str, SegmentAudio]]) -> int:
    return sum(segment.duration_ms for _text, segment in pieces)


def _next_after(sentences: list[dict], index: int) -> dict | None:
    if index + 1 >= len(sentences):
        return None
    return {"sentenceOrdinal": sentences[index + 1]["ordinal"], "offsetMs": 0}


def _timeline(entries: list[_Entry]) -> tuple[list[dict], int]:
    timeline: list[dict] = []
    cursor_ms = 0
    for entry in entries:
        start_ms = cursor_ms
        end_ms = start_ms + entry.length_ms
        timeline.append(
            {
                "sentenceOrdinal": entry.sentence_ordinal,
                "startMs": start_ms,
                "endMs": end_ms,
            }
        )
        cursor_ms = end_ms
    return timeline, cursor_ms


def build_playback_block(
    tts: TtsService,
    data_dir: Path,
    sentences: list[dict],
    target_index: int,
    *,
    max_ms: int | None,
    offset_ms: int = 0,
    next_chapter_ordinal: int | None,
    priority: SynthesisPriority = SynthesisPriority.USER,
) -> dict:
    target = sentences[target_index]
    # Only the chapter's first sentence may be split, and only to make the
    # first block quick: the two pieces still belong to that same sentence.
    split_target = target_index == 0

    if max_ms is None:
        piece_texts = _sentence_piece_texts(target, split_long=split_target)
        first, more_pieces = _first_entry_for_offset(
            tts, target["ordinal"], piece_texts, offset_ms, priority
        )
        entries = [first]
        if more_pieces:
            next_cursor = {
                "sentenceOrdinal": target["ordinal"],
                "offsetMs": offset_ms + first.length_ms,
            }
            chapter_end = False
        else:
            next_cursor = _next_after(sentences, target_index)
            chapter_end = next_cursor is None
    else:
        target_pieces = _sentence_pieces(
            tts, target, split_long=split_target, priority=priority
        )
        target_duration = _sentence_duration(target_pieces)
        if offset_ms < 0 or offset_ms >= target_duration:
            raise PlaybackOffsetError("请求的句内位置超出了这一句")
        entries = _entries_from_offset(target["ordinal"], target_pieces, offset_ms)
        total_ms = sum(entry.length_ms for entry in entries)
        last_index = target_index
        for index in range(target_index + 1, len(sentences)):
            if total_ms >= max_ms:
                break
            sentence = sentences[index]
            pieces = _sentence_pieces(
                tts, sentence, split_long=False, priority=priority
            )
            sentence_ms = _sentence_duration(pieces)
            if total_ms + sentence_ms > max_ms:
                break
            entries.extend(
                _entries_from_offset(sentence["ordinal"], pieces, 0)
            )
            total_ms += sentence_ms
            last_index = index
        next_cursor = _next_after(sentences, last_index)
        chapter_end = next_cursor is None

    timeline, duration_ms = _timeline(entries)
    if (
        len(entries) == 1
        and entries[0].start_ms == 0
        and entries[0].length_ms == entries[0].segment.duration_ms
    ):
        audio_url = f"/api/audio/{entries[0].segment.cache_key}"
        media_type = entries[0].segment.media_type
    else:
        block_key = _ensure_block_file(data_dir, entries)
        audio_url = f"/api/blocks/{block_key}"
        media_type = AAC_MEDIA_TYPE

    return {
        "sentenceId": target.get("id"),
        "audioUrl": audio_url,
        "mediaType": media_type,
        "durationMs": duration_ms,
        "timeline": timeline,
        "next": next_cursor,
        "chapterEnd": chapter_end,
        "nextChapterOrdinal": next_chapter_ordinal,
    }
