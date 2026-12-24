from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Sentence:
    id: str
    ordinal: int
    text: str
    start_offset: int
    end_offset: int

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ordinal": self.ordinal,
            "text": self.text,
            "startOffset": self.start_offset,
            "endOffset": self.end_offset,
        }


@dataclass
class Paragraph:
    ordinal: int
    text: str
    sentences: list[Sentence]

    def to_dict(self) -> dict:
        return {
            "ordinal": self.ordinal,
            "text": self.text,
            "sentences": [sentence.to_dict() for sentence in self.sentences],
        }


@dataclass
class Chapter:
    ordinal: int
    title: str
    paragraphs: list[Paragraph]

    @property
    def sentence_count(self) -> int:
        return sum(len(paragraph.sentences) for paragraph in self.paragraphs)

    def to_dict(self) -> dict:
        return {
            "ordinal": self.ordinal,
            "title": self.title,
            "paragraphs": [paragraph.to_dict() for paragraph in self.paragraphs],
        }
