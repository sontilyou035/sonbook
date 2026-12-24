from __future__ import annotations

from dataclasses import dataclass, field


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


@dataclass(frozen=True)
class ParagraphBlock:
    paragraph_ordinal: int

    def to_dict(self) -> dict:
        return {"type": "paragraph", "paragraphOrdinal": self.paragraph_ordinal}


@dataclass(frozen=True)
class ImageBlock:
    asset: str
    media_type: str
    alt: str = ""

    def to_dict(self) -> dict:
        return {
            "type": "image",
            "asset": self.asset,
            "mediaType": self.media_type,
            "alt": self.alt,
        }


@dataclass
class Chapter:
    ordinal: int
    title: str
    paragraphs: list[Paragraph]
    blocks: list[ParagraphBlock | ImageBlock] = field(default_factory=list)

    @property
    def sentence_count(self) -> int:
        return sum(len(paragraph.sentences) for paragraph in self.paragraphs)

    def to_dict(self) -> dict:
        return {
            "ordinal": self.ordinal,
            "title": self.title,
            "paragraphs": [paragraph.to_dict() for paragraph in self.paragraphs],
            "blocks": [block.to_dict() for block in self.blocks],
        }
