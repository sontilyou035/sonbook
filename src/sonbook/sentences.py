"""Sentence boundaries for Sonbook's text model.

Sentences are the unit for 跟读高亮 and resume positions, so the rules live in
one small module. A sentence keeps its trailing punctuation and closing quote.
"""

from __future__ import annotations

_TERMINATORS = "。！？!?…"
_CLOSERS = "”’」』）)]】》〉\"'"


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Return trimmed (start, end) spans for every sentence in *text*."""

    spans: list[tuple[int, int]] = []
    length = len(text)
    start = 0
    index = 0

    def append_span(span_start: int, span_end: int) -> None:
        while span_start < span_end and text[span_start].isspace():
            span_start += 1
        while span_end > span_start and text[span_end - 1].isspace():
            span_end -= 1
        if span_end > span_start:
            spans.append((span_start, span_end))

    while index < length:
        char = text[index]
        boundary = False
        if char in _TERMINATORS:
            boundary = True
        elif char == ".":
            previous = text[index - 1] if index > 0 else ""
            following = text[index + 1] if index + 1 < length else ""
            if previous.isdigit() and following.isdigit():
                boundary = False
            elif following and (following.isalnum() or following in "_/"):
                # Decimal numbers, domains and abbreviations such as "e.g."
                boundary = False
            else:
                boundary = True

        if not boundary:
            index += 1
            continue

        end = index + 1
        while end < length and (text[end] in _TERMINATORS or text[end] == "."):
            end += 1
        while end < length and text[end] in _CLOSERS:
            end += 1

        append_span(start, end)
        next_start = end
        while next_start < length and text[next_start].isspace():
            next_start += 1
        start = next_start
        index = next_start

    append_span(start, length)
    return spans
