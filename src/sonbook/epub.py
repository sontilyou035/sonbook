from __future__ import annotations

import hashlib
import io
import mimetypes
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .models import Chapter, ImageBlock, Paragraph, ParagraphBlock, Sentence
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
class TocEntry:
    title: str
    path: str


@dataclass(frozen=True)
class EpubInfo:
    title: str
    author: str | None
    spine_paths: tuple[str, ...]
    cover_path: str | None
    cover_media_type: str | None
    toc: tuple[TocEntry, ...] = ()
    media_types: dict[str, str] = field(default_factory=dict)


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
    images: tuple["ParsedImage", ...] = ()


@dataclass(frozen=True)
class TextBlock:
    text: str
    is_heading: bool = False


@dataclass(frozen=True)
class ImageRef:
    path: str
    alt: str = ""


@dataclass(frozen=True)
class ParsedImage:
    asset: str
    data: bytes
    media_type: str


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
_IMAGE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}
_BARE_NOTE_NUMBER = re.compile(r"\d+")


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


def _superscript_text(element: ET.Element) -> str:
    """Keep a bare numeric superscript as a bracketed footnote marker.

    Footnote markers are displayed but must not be spoken. The content model
    has no separate speech text, so a bare ``<sup>2</sup>`` becomes ``[2]``,
    matching the marker form that TTS normalization already strips.
    """

    text = _normalize_text("".join(element.itertext()))
    if text and _BARE_NOTE_NUMBER.fullmatch(text):
        return f"[{text}]"
    return text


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


def _resolve_target(base_dir: str, href: str) -> tuple[str, str | None]:
    raw = href.split("?", 1)[0]
    path_part, _, fragment = raw.partition("#")
    target = unquote(path_part)
    path = posixpath.normpath(posixpath.join(base_dir, target))
    return path.lstrip("/"), unquote(fragment) or None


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

            toc = _read_toc(archive, opf, items, spine_paths)
            media_types = {
                item.path: item.media_type
                for item in items.values()
                if item.media_type
            }

            return EpubInfo(
                title=title,
                author=author,
                spine_paths=tuple(spine_paths),
                cover_path=cover_path,
                cover_media_type=cover_media_type,
                toc=toc,
                media_types=media_types,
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


def _read_toc(
    archive: zipfile.ZipFile,
    opf: ET.Element,
    items: dict[str, EpubItem],
    spine_paths: list[str],
) -> tuple[TocEntry, ...]:
    """Read the book's own table of contents (NCX) in document order."""

    toc_item: EpubItem | None = None
    spine = _find_first(opf, "spine")
    if spine is not None:
        toc_id = spine.attrib.get("toc", "").strip()
        if toc_id:
            toc_item = items.get(toc_id)
    if toc_item is None:
        toc_item = next(
            (item for item in items.values() if item.media_type == "application/x-dtbncx+xml"),
            None,
        )
    if toc_item is None:
        return ()

    root = _parse_xml(_read_member(archive, toc_item.path), toc_item.path)
    nav_map = _find_first(root, "navMap")
    if nav_map is None:
        return ()

    allowed = set(spine_paths)
    base_dir = posixpath.dirname(toc_item.path)
    entries: list[TocEntry] = []
    seen: set[str] = set()
    for nav_point in nav_map.iter():
        if _local(nav_point.tag) != "navPoint":
            continue
        nav_label = next(
            (child for child in nav_point if _local(child.tag) == "navLabel"), None
        )
        text_element = _find_first(nav_label, "text") if nav_label is not None else None
        content = next(
            (child for child in nav_point if _local(child.tag) == "content"), None
        )
        title = _element_text(text_element)
        if not title or content is None:
            continue
        path = _resolve_href(base_dir, content.attrib.get("src", ""))
        if path not in allowed or path in seen:
            continue
        seen.add(path)
        entries.append(TocEntry(title=title, path=path))
    return tuple(entries)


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
                elif tag == "sup":
                    parts.append(_superscript_text(child))
                else:
                    walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(element)
    return _normalize_text("".join(parts))


def _extract_document(
    data: bytes, path: str, available: set[str]
) -> tuple[str, list[TextBlock | ImageRef]]:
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
    blocks: list[TextBlock | ImageRef] = []
    buffer: list[str] = []

    def flush() -> None:
        text = _normalize_text("".join(buffer))
        buffer.clear()
        if text:
            blocks.append(TextBlock(text=text))

    def add_image(node: ET.Element) -> None:
        src = node.attrib.get("src", "")
        if not src:
            src = node.attrib.get("{http://www.w3.org/1999/xlink}href", "")
        if not src:
            src = node.attrib.get("href", "")
        if not src or src.startswith(("data:", "http://", "https://", "//")):
            return
        target, _fragment = _resolve_target(posixpath.dirname(path), src)
        if target not in available:
            return
        flush()
        blocks.append(ImageRef(path=target, alt=node.attrib.get("alt", "").strip()))

    def process(node: ET.Element) -> None:
        tag = _local(node.tag)
        if tag in _SKIP_TAGS:
            return
        if tag in {"img", "image"}:
            add_image(node)
            return
        if tag == "sup":
            buffer.append(_superscript_text(node))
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


def _titled_blocks(
    entry_title: str | None,
    blocks: list[TextBlock | ImageRef],
    head_title: str,
    book_title: str,
    chapter_ordinal: int,
) -> tuple[str, list[TextBlock | ImageRef]]:
    remaining = list(blocks)
    if entry_title:
        title = _normalize_text(entry_title)
        if (
            remaining
            and isinstance(remaining[0], TextBlock)
            and _normalize_text(remaining[0].text) == title
        ):
            remaining = remaining[1:]
        return title, remaining

    title: str | None = None
    after_title: list[TextBlock | ImageRef] = []
    for block in remaining:
        if title is None and isinstance(block, TextBlock) and block.is_heading:
            title = block.text
            continue
        after_title.append(block)
    if (
        title is None
        and after_title
        and isinstance(after_title[0], TextBlock)
        and _looks_like_title(after_title[0].text)
    ):
        title = after_title[0].text
        after_title = after_title[1:]
    if title is None:
        if head_title and head_title != book_title:
            title = head_title
        else:
            title = f"第 {chapter_ordinal + 1} 章"
    return title, after_title


def _blocks_to_chapter(
    title: str,
    blocks: list[TextBlock | ImageRef],
    book_id: str,
    chapter_ordinal: int,
    resolve_image,
    allow_image_only: bool,
) -> Chapter | None:
    paragraphs: list[Paragraph] = []
    chapter_blocks: list[ParagraphBlock | ImageBlock] = []
    sentence_ordinal = 0
    for block in blocks:
        if isinstance(block, ImageRef):
            resolved = resolve_image(block)
            if resolved is None:
                continue
            asset, media_type = resolved
            chapter_blocks.append(
                ImageBlock(asset=asset, media_type=media_type, alt=block.alt)
            )
            continue
        text = block.text
        spans = split_sentences(text)
        if not spans:
            continue
        sentences = []
        for start, end in spans:
            sentences.append(
                Sentence(
                    id=f"{book_id}:{chapter_ordinal}:{sentence_ordinal}",
                    ordinal=sentence_ordinal,
                    text=text[start:end],
                    start_offset=start,
                    end_offset=end,
                )
            )
            sentence_ordinal += 1
        paragraphs.append(
            Paragraph(ordinal=len(paragraphs), text=text, sentences=sentences)
        )
        chapter_blocks.append(ParagraphBlock(paragraph_ordinal=len(paragraphs) - 1))
    if not paragraphs:
        if not (allow_image_only and chapter_blocks):
            return None
    return Chapter(
        ordinal=chapter_ordinal,
        title=title,
        paragraphs=paragraphs,
        blocks=chapter_blocks,
    )


def parse_epub(data: bytes, book_id: str, fallback_title: str) -> ParsedBook:
    info = inspect_epub(data, fallback_title)
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise EpubError("无法读取该 EPUB 文件：文件已损坏或不是有效的 EPUB") from exc

    with archive:
        chapters: list[Chapter] = []
        available = set(archive.namelist())
        documents: dict[str, tuple[str, list[TextBlock | ImageRef]]] = {}
        image_assets: dict[str, ParsedImage] = {}
        image_cache: dict[str, tuple[str, str] | None] = {}

        def document(path: str) -> tuple[str, list[TextBlock | ImageRef]]:
            if path not in documents:
                documents[path] = _extract_document(
                    _read_member(archive, path), path, available
                )
            return documents[path]

        def resolve_image(ref: ImageRef) -> tuple[str, str] | None:
            if ref.path in image_cache:
                return image_cache[ref.path]
            media_type = info.media_types.get(ref.path, "")
            if not media_type.startswith("image/"):
                media_type = mimetypes.guess_type(ref.path)[0] or ""
            if not media_type.startswith("image/"):
                image_cache[ref.path] = None
                return None
            try:
                data = _read_member(archive, ref.path)
            except EpubError:
                image_cache[ref.path] = None
                return None
            extension = image_extension(media_type, ref.path)
            asset = f"{hashlib.sha256(data).hexdigest()}{extension}"
            if asset not in image_assets:
                image_assets[asset] = ParsedImage(
                    asset=asset, data=data, media_type=media_type
                )
            image_cache[ref.path] = (asset, media_type)
            return image_cache[ref.path]

        toc_by_path = {entry.path: entry for entry in info.toc}
        groups: list[tuple[TocEntry | None, list[str]]] = []
        if toc_by_path:
            current: tuple[TocEntry | None, list[str]] | None = None
            for path in info.spine_paths:
                entry = toc_by_path.get(path)
                if entry is not None:
                    current = (entry, [])
                    groups.append(current)
                if current is not None:
                    current[1].append(path)
        else:
            groups = [(None, [path]) for path in info.spine_paths]

        for entry, paths in groups:
            head_title = ""
            raw_blocks: list[TextBlock | ImageRef] = []
            for path in paths:
                document_head_title, document_blocks = document(path)
                if not head_title:
                    head_title = document_head_title
                raw_blocks.extend(document_blocks)
            title, chapter_blocks = _titled_blocks(
                entry.title if entry is not None else None,
                raw_blocks,
                head_title,
                info.title,
                len(chapters),
            )
            chapter = _blocks_to_chapter(
                title,
                chapter_blocks,
                book_id,
                len(chapters),
                resolve_image,
                allow_image_only=entry is not None,
            )
            if chapter is None:
                continue
            chapters.append(chapter)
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

    return ParsedBook(
        title=info.title,
        author=info.author,
        chapters=chapters,
        cover=cover_data,
        images=tuple(image_assets.values()),
    )


def image_extension(media_type: str, href: str) -> str:
    normalized = media_type.split(";", 1)[0].strip().lower()
    if normalized in _IMAGE_EXTENSIONS:
        return _IMAGE_EXTENSIONS[normalized]
    suffix = posixpath.splitext(href)[1].lower()
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"}:
        return suffix
    return ".img"


def cover_extension(media_type: str, href: str) -> str:
    return image_extension(media_type, href)
