from __future__ import annotations

from sonbook.tts_providers import split_enumeration_text


def test_enumeration_text_splits_at_zhongdun_for_audible_pauses() -> None:
    assert split_enumeration_text("今天，AI、long COVID 这样的词。") == [
        "今天，AI",
        "long COVID 这样的词。",
    ]


def test_text_without_enumeration_remains_one_chunk() -> None:
    assert split_enumeration_text("没有顿号的句子。") == ["没有顿号的句子。"]
