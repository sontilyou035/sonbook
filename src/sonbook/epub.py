from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .models import Chapter, Paragraph, Sentence
from .sentences import split_sentences


class EpubError(Exception):
    """The uploaded file cannot be read as a supported EPUB."""


@dataclass(frozen=True)
class EpubItem:
    id: str
    href: str
    media_type: str
    properties: str
    path: str


@dataclass(frozen=True)
class EpubInfo:
    title: str
    author: str | None
    spine_paths: tuple[str, ...]
    cover_path: str | None
    cover_media_type: str | None


@dataclass(frozen=True)
class CoverData:
    data: bytes
    media_type: str
    href: str


@dataclass(frozen=True)
class ParsedBook:
    title: str
    author: str | None
    chapters: list[Chapter]
    cover: CoverData | None


@dataclass(frozen=True)
class TextBlock:
    text: str
    is_heading: bool = False


_XHTML_MEDIA_TYPES = {"application/xhtml+xml", "text/html"}
_SKIP_TAGS = {"head", "style", "script", "noscript"}
_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_BLOCK_TAGS = {
    "p",
    "div",
    "blockquote",
    "li",
    "ul",
    "ol",
    "pre",
    "table",
    "tr",
    "td",
    "th",
    "section",
    "article",
    "aside",
    "header",
    "footer",
    "figure",
    "figcaption",
    "dl",
    "dt",
    "dd",
}
_COVER_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _find_first(root: ET.Element, name: str) -> ET.Element | None:
    for element in root.iter():
        if _local(element.tag) == name:
            return element
    return None


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if _local(child.tag) == name]


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _element_text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return _normalize_text("".join(element.itertext()))


def _parse_xml(data: bytes, label: str) -> ET.Element:
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise EpubError(f"EPUB 中的 {label} 无法解析，文件可能已损坏") from exc


def _resolve_href(base_dir: str, href: str) -> str:
    target = unquote(href.split("#", 1)[0]).split("?", 1)[0]
    path = posixpath.normpath(posixpath.join(base_dir, target))
    return path.lstrip("/")


def _read_member(archive: zipfile.ZipFile, name: str) -> bytes:
    try:
        return archive.read(name)
    except (KeyError, zipfile.BadZipFile, OSError, RuntimeError, zlib.error, EOFError) as exc:
        raise EpubError(f"无法读取 EPUB 内的文件：{name}") from exc


def inspect_epub(data: bytes, fallback_title: str) -> EpubInfo:
    """Validate the EPUB container and read its metadata without parsing正文."""

    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise EpubError("无法读取该 EPUB 文件：文件已损坏或不是有效的 EPUB") from exc

    try:
        with archive:
            names = set(archive.namelist())
            if "META-INF/container.xml" not in names:
                raise EpubError("无法读取该 EPUB 文件：缺少 META-INF/container.xml")
            container = _parse_xml(
                _read_member(archive, "META-INF/container.xml"),
                "META-INF/container.xml",
            )
            rootfile = _find_first(container, "rootfile")
            opf_path = _resolve_href("", rootfile.attrib.get("full-path", "")) if rootfile is not None else ""
            if not opf_path or opf_path not in names:
                raise EpubError("无法读取该 EPUB 文件：缺少内容清单（OPF）")
            opf = _parse_xml(_read_member(archive, opf_path), opf_path)

            metadata = _find_first(opf, "metadata")
            manifest = _find_first(opf, "manifest")
            spine = _find_first(opf, "spine")
            if manifest is None or spine is None:
                raise EpubError("无法读取该 EPUB 文件：缺少目录清单或阅读顺序")

            items: dict[str, EpubItem] = {}
            for item in _children(manifest, "item"):
                item_id = item.attrib.get("id", "").strip()
                href = item.attrib.get("href", "").strip()
                if not item_id or not href:
                    continue
                media_type = item.attrib.get("media-type", "").strip().lower()
                items[item_id] = EpubItem(
                    id=item_id,
                    href=href,
                    media_type=media_type,
                    properties=item.attrib.get("properties", ""),
                    path=_resolve_href(posixpath.dirname(opf_path), href),
                )

            spine_paths: list[str] = []
            for itemref in _children(spine, "itemref"):
                item_id = itemref.attrib.get("idref", "").strip()
                item = items.get(item_id)
                if item is None:
                    raise EpubError("无法读取该 EPUB 文件：阅读顺序引用了不存在的文件")
                if item.media_type not in _XHTML_MEDIA_TYPES:
                    continue
                if item.path not in names:
                    raise EpubError(f"无法读取该 EPUB 文件：缺少章节文件 {item.href}")
                spine_paths.append(item.path)
            if not spine_paths:
                raise EpubError("EPUB 中没有可阅读的章节")

            title = _element_text(_find_first(metadata, "title")) if metadata is not None else ""
            author_element = _find_first(metadata, "creator") if metadata is not None else None
            author = _element_text(author_element) or None
            if not title:
                title = fallback_title.strip() or "未命名书籍"

            cover = _cover_item(metadata, items)
            cover_path = None
            cover_media_type = None
            if cover is not None and cover.path in names:
                cover_path = cover.path
                cover_media_type = cover.media_type or None

            return EpubInfo(
                title=title,
                author=author,
                spine_paths=tuple(spine_paths),
                cover_path=cover_path,
                cover_media_type=cover_media_type,
            )
    except EpubError:
        raise
    except (KeyError, zipfile.BadZipFile, OSError, RuntimeError, zlib.error, EOFError) as exc:
        raise EpubError("无法读取该 EPUB 文件：文件已损坏或不是有效的 EPUB") from exc


def _cover_item(metadata: ET.Element | None, items: dict[str, EpubItem]) -> EpubItem | None:
    cover_id: str | None = None
    if metadata is not None:
        for element in metadata.iter():
            if _local(element.tag) == "meta" and element.attrib.get("name", "").lower() == "cover":
                cover_id = element.attrib.get("content")
                if cover_id:
                    break
    if cover_id and cover_id in items:
        return items[cover_id]
    for item in items.values():
        if "cover-image" in item.properties.split():
            return item
    for item in items.values():
        if item.media_type.startswith("image/") and (
            "cover" in item.id.lower() or "cover" in item.href.lower()
        ):
            return item
    return None


def _inline_text(element: ET.Element) -> str:
    parts: list[str] = []

    def walk(node: ET.Element) -> None:
        if node.text:
            parts.append(node.text)
        for child in node:
            tag = _local(child.tag)
            if tag not in _SKIP_TAGS:
                if tag == "br":
                    parts.append(" ")
                else:
                    walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(element)
    return _normalize_text("".join(parts))


def _extract_document(data: bytes, path: str) -> tuple[str, list[TextBlock]]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise EpubError(f"章节文件 {path} 无法解析，文件可能已损坏") from exc

    head_title = None
    head = _find_first(root, "head")
    if head is not None:
        title_element = _find_first(head, "title")
        head_title = _element_text(title_element) or None

    body = _find_first(root, "body")
    if body is None:
        body = root
    blocks: list[TextBlock] = []
    buffer: list[str] = []

    def flush() -> None:
        text = _normalize_text("".join(buffer))
        buffer.clear()
        if text:
            blocks.append(TextBlock(text=text))

    def process(node: ET.Element) -> None:
        tag = _local(node.tag)
        if tag in _SKIP_TAGS:
            return
        if tag == "br":
            buffer.append(" ")
            return
        if tag in _HEADING_TAGS:
            flush()
            text = _inline_text(node)
            if text:
                blocks.append(TextBlock(text=text, is_heading=True))
            return
        if tag in _BLOCK_TAGS:
            flush()
            if node.text:
                buffer.append(node.text)
            for child in node:
                process(child)
                if child.tail:
                    buffer.append(child.tail)
            flush()
            return
        if node.text:
            buffer.append(node.text)
        for child in node:
            process(child)
            if child.tail:
                buffer.append(child.tail)

    process(body)
    flush()
    return head_title or "", blocks


def _looks_like_title(text: str) -> bool:
    # Chapter titles may be questions or exclamations, but a full stop ending
    # usually means this is the first sentence of the body.
    return len(text) <= 40 and not text.endswith(("。", ".", "…"))


def _extract_chapter(
    data: bytes,
    path: str,
    book_title: str,
    book_id: str,
    chapter_ordinal: int,
) -> tuple[str, list[Paragraph]] | None:
    head_title, blocks = _extract_document(data, path)

    chapter_title: str | None = None
    paragraph_texts: list[str] = []
    for block in blocks:
        if chapter_title is None and block.is_heading:
            chapter_title = block.text
            continue
        paragraph_texts.append(block.text)

    if chapter_title is None and paragraph_texts and _looks_like_title(paragraph_texts[0]):
        chapter_title = paragraph_texts.pop(0)

    if chapter_title is None:
        if head_title and head_title != book_title:
            chapter_title = head_title
        else:
            chapter_title = f"第 {chapter_ordinal + 1} 章"

    paragraphs: list[Paragraph] = []
    sentence_ordinal = 0
    for paragraph_text in paragraph_texts:
        spans = split_sentences(paragraph_text)
        if not spans:
            continue
        sentences = []
        for start, end in spans:
            sentences.append(
                Sentence(
                    id=f"{book_id}:{chapter_ordinal}:{sentence_ordinal}",
                    ordinal=sentence_ordinal,
                    text=paragraph_text[start:end],
                    start_offset=start,
                    end_offset=end,
                )
            )
            sentence_ordinal += 1
        paragraphs.append(
            Paragraph(ordinal=len(paragraphs), text=paragraph_text, sentences=sentences)
        )

    if not paragraphs:
        return None
    return chapter_title, paragraphs


def parse_epub(data: bytes, book_id: str, fallback_title: str) -> ParsedBook:
    info = inspect_epub(data, fallback_title)
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise EpubError("无法读取该 EPUB 文件：文件已损坏或不是有效的 EPUB") from exc

    with archive:
        chapters: list[Chapter] = []
        for path in info.spine_paths:
            extracted = _extract_chapter(
                _read_member(archive, path),
                path,
                info.title,
                book_id,
                len(chapters),
            )
            if extracted is None:
                continue
            title, paragraphs = extracted
            chapters.append(Chapter(ordinal=len(chapters), title=title, paragraphs=paragraphs))
        if not chapters:
            raise EpubError("EPUB 中没有可阅读的正文")

        cover_data = None
        if info.cover_path:
            try:
                cover_bytes = archive.read(info.cover_path)
            except (KeyError, zipfile.BadZipFile, OSError, RuntimeError, zlib.error, EOFError):
                cover_bytes = None
            if cover_bytes:
                cover_data = CoverData(
                    data=cover_bytes,
                    media_type=info.cover_media_type or "application/octet-stream",
                    href=info.cover_path,
                )

    return ParsedBook(title=info.title, author=info.author, chapters=chapters, cover=cover_data)


def cover_extension(media_type: str, href: str) -> str:
    normalized = media_type.split(";", 1)[0].strip().lower()
    if normalized in _COVER_EXTENSIONS:
        return _COVER_EXTENSIONS[normalized]
    suffix = posixpath.splitext(href)[1].lower()
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"}:
        return suffix
    return ".img"
