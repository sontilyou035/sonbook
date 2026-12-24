"""Shared helpers for the stored chapter content model.

The API and the background queue must see the same sentences and split a
chapter's first sentence into the same speech pieces, otherwise their cache
keys would drift apart.
"""

from __future__ import annotations

MAX_FIRST_PIECE_CHARS = 32
_CLAUSE_PUNCTUATION = "，,"


def chapter_sentences(content: dict) -> list[dict]:
    """Flatten a chapter's paragraphs into its sentences in reading order."""

    return [
        sentence
        for paragraph in content.get("paragraphs", [])
        for sentence in paragraph.get("sentences", [])
    ]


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


def plan_sentence_pieces(text: str, *, split_long: bool) -> list[str]:
    """Speech pieces for one sentence.

    Only the chapter's first sentence is split long, and only to make the
    first block quick. Every other sentence is one piece.
    """

    if split_long:
        return split_sentence_pieces(text)
    stripped = text.strip()
    return [stripped] if stripped else []
