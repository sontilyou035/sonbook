"""Build the small EPUB files used by the backend and browser tests.

Run from the repository root:

    .venv/bin/python tests/fixtures/build_fixtures.py

The generated files are committed so the tests do not have to build them at
run time.
"""

from __future__ import annotations

import html
import struct
import zipfile
import zlib
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent

XHTML_HEAD = """<?xml version='1.0' encoding='utf-8'?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>{title}</title></head>
  <body>
"""


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + chunk_type
        + data
        + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    )


def make_cover_png(width: int, height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> bytes:
    rows = []
    for y in range(height):
        ratio = y / max(height - 1, 1)
        colour = bytes(round(top[i] + (bottom[i] - top[i]) * ratio) for i in range(3))
        rows.append(b"\x00" + colour * width)
    raw = b"".join(rows)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )


def chapter_xhtml(title: str, paragraphs: list[str]) -> bytes:
    body = "".join(f"<p>{html.escape(paragraph)}</p>" for paragraph in paragraphs)
    return xhtml_document(title, f"<h1>{html.escape(title)}</h1>{body}")


def xhtml_document(title: str, body: str) -> bytes:
    return (
        XHTML_HEAD.format(title=html.escape(title))
        + f"{body}\n  </body>\n</html>\n"
    ).encode("utf-8")


def build_epub_from_parts(
    path: Path,
    *,
    title: str,
    author: str,
    uid: str,
    spine: list[str],
    toc: list[tuple[str, str]],
    documents: dict[str, bytes],
    images: dict[str, bytes] | None = None,
    cover_png: bytes | None = None,
) -> None:
    manifest: list[str] = []
    extra_files: list[tuple[str, bytes]] = []
    document_ids: dict[str, str] = {}

    if cover_png is not None:
        manifest.append('<item id="cover-image" href="cover.png" media-type="image/png"/>')
        extra_files.append(("cover.png", cover_png))

    for index, (href, data) in enumerate(documents.items(), start=1):
        item_id = f"document{index}"
        document_ids[href] = item_id
        manifest.append(
            f'<item id="{item_id}" href="{html.escape(href)}" media-type="application/xhtml+xml"/>'
        )
        extra_files.append((href, data))

    for index, (href, data) in enumerate((images or {}).items(), start=1):
        manifest.append(
            f'<item id="image{index}" href="{html.escape(href)}" media-type="image/png"/>'
        )
        extra_files.append((href, data))

    manifest.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')

    chapter_spine: list[str] = []
    for href in spine:
        chapter_spine.append(f'<itemref idref="{document_ids[href]}"/>')

    nav_points: list[str] = []
    for index, (label, href) in enumerate(toc, start=1):
        nav_points.append(
            f'<navPoint id="navPoint-{index}" playOrder="{index}">'
            f"<navLabel><text>{html.escape(label)}</text></navLabel>"
            f'<content src="{html.escape(href)}"/></navPoint>'
        )

    cover_meta = '<meta name="cover" content="cover-image"/>' if cover_png is not None else ""

    opf = f"""<?xml version='1.0' encoding='utf-8'?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{html.escape(title)}</dc:title>
    <dc:creator>{html.escape(author)}</dc:creator>
    <dc:language>zh</dc:language>
    <dc:identifier id="bookid">{html.escape(uid)}</dc:identifier>
    {cover_meta}
  </metadata>
  <manifest>
    {' '.join(manifest)}
  </manifest>
  <spine toc="ncx">
    {' '.join(chapter_spine)}
  </spine>
</package>
"""
    ncx = f"""<?xml version='1.0' encoding='utf-8'?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head><meta name="dtb:uid" content="{html.escape(uid)}"/></head>
  <docTitle><text>{html.escape(title)}</text></docTitle>
  <navMap>{''.join(nav_points)}</navMap>
</ncx>
"""
    container = """<?xml version='1.0' encoding='utf-8'?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("content.opf", opf)
        archive.writestr("toc.ncx", ncx)
        for name, data in extra_files:
            archive.writestr(name, data)


def build_epub(
    path: Path,
    title: str,
    author: str,
    chapters: list[dict[str, object]],
    cover_png: bytes | None = None,
    uid: str = "sonbook-test-book",
) -> None:
    documents: dict[str, bytes] = {}
    spine: list[str] = []
    toc: list[tuple[str, str]] = []
    for index, chapter in enumerate(chapters, start=1):
        href = f"chapter{index}.xhtml"
        chapter_title = str(chapter["title"])
        raw = chapter.get("raw_xhtml")
        if raw is not None:
            data = raw if isinstance(raw, bytes) else str(raw).encode("utf-8")
        else:
            data = chapter_xhtml(chapter_title, list(chapter.get("paragraphs", [])))
        documents[href] = data
        spine.append(href)
        toc.append((chapter_title, href))
    build_epub_from_parts(
        path,
        title=title,
        author=author,
        uid=uid,
        spine=spine,
        toc=toc,
        documents=documents,
        cover_png=cover_png,
    )


def main() -> None:
    filler = [
        f"填充段落 {index}：这是用来验证纵向滚动的文字。" for index in range(1, 31)
    ]
    build_epub(
        FIXTURE_DIR / "first-book.epub",
        title="测试之书",
        author="测试作者",
        uid="sonbook-first-book",
        cover_png=make_cover_png(120, 180, (122, 62, 40), (224, 181, 111)),
        chapters=[
            {
                "title": "第一章 开始",
                "paragraphs": [
                    "这是第一句。这是第二句！",
                    "他说：“今天很好。”然后离开了。",
                    "圆周率是 3.14，不是句号。English sentence. Another one!",
                    *filler,
                ],
            },
            {
                "title": "第二章 继续",
                "paragraphs": ["这是第二章的内容。不应和第一章同时出现。"],
            },
        ],
    )
    build_epub(
        FIXTURE_DIR / "second-book.epub",
        title="另一本书",
        author="另一位作者",
        uid="sonbook-second-book",
        cover_png=make_cover_png(120, 180, (38, 74, 88), (164, 199, 190)),
        chapters=[
            {
                "title": "唯一一章",
                "paragraphs": ["另一本书的正文。"],
            }
        ],
    )
    build_epub(
        FIXTURE_DIR / "long-sentence.epub",
        title="长句之书",
        author="长句作者",
        uid="sonbook-long-sentence",
        chapters=[
            {
                "title": "长句一章",
                "paragraphs": [
                    "在很久很久以前，有一个很长很长的故事从这里开始，并且一直讲到了今天还没有结束。",
                    "下一句很短。",
                    "这是一个出现在后面的非常非常长的句子，它真的不应该在播放块里被切开。",
                ],
            },
            {
                "title": "长句二章",
                "paragraphs": ["另一章。"],
            },
        ],
    )
    build_auto_scroll_epub()
    build_epub(
        FIXTURE_DIR / "malformed-chapter.epub",
        title="损坏的章节",
        author="某人",
        uid="sonbook-malformed-chapter",
        chapters=[
            {
                "title": "打不开的章节",
                "raw_xhtml": (
                    "<?xml version='1.0' encoding='utf-8'?>\n"
                    '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>没有闭合的段落'
                ),
            }
        ],
    )
    build_epub_from_parts(
        FIXTURE_DIR / "toc-grouped.epub",
        title="目录分组之书",
        author="目录作者",
        uid="sonbook-toc-grouped",
        spine=["part1.xhtml", "part2.xhtml", "part3.xhtml"],
        toc=[
            ("第一章 开篇", "part1.xhtml"),
            ("第二章 收尾", "part3.xhtml"),
        ],
        documents={
            "part1.xhtml": xhtml_document(
                "第一章 开篇",
                "<h1>第一章 开篇</h1>"
                "<p>第一章第一段。</p><p>第一章第二段。</p>",
            ),
            "part2.xhtml": xhtml_document(
                "第一章 开篇",
                "<h2>第一章节外小节</h2><p>续篇内容。</p>",
            ),
            "part3.xhtml": xhtml_document(
                "第二章 收尾",
                "<h1>第二章 收尾</h1><p>第二章内容。</p>",
            ),
        },
    )
    build_epub_from_parts(
        FIXTURE_DIR / "illustrated.epub",
        title="图文之书",
        author="插图作者",
        uid="sonbook-illustrated",
        spine=["main.xhtml"],
        toc=[("图文一章", "main.xhtml")],
        documents={
            "main.xhtml": xhtml_document(
                "图文一章",
                "<h1>图文一章</h1>"
                "<p>段落文字。这里有两句。</p>"
                '<p><img src="images/figure1.png" alt="示意图一"/></p>'
                "<p>图后文字。</p>"
                '<p>先有文字<img src="images/figure2.png" alt="示意图二"/>后有文字。</p>'
                '<p>带脚注的句子<sup><a href="#footnote-1">[1]</a></sup>后续文字。</p>'
                '<p id="footnote-1">[1] 这是脚注的说明文字。</p>',
            )
        },
        images={
            "images/figure1.png": make_cover_png(60, 40, (60, 92, 120), (180, 204, 214)),
            "images/figure2.png": make_cover_png(40, 40, (120, 70, 48), (208, 168, 124)),
        },
    )
    build_epub(
        FIXTURE_DIR / "footnote-sup.epub",
        title="上标之书",
        author="上标作者",
        uid="sonbook-footnote-sup",
        chapters=[
            {
                "title": "上标一章",
                "raw_xhtml": xhtml_document(
                    "上标一章",
                    "<h1>上标一章</h1>"
                    "<p>裸上标<sup>2</sup>之后的文字。</p>",
                ),
            }
        ],
    )
    build_epub(
        FIXTURE_DIR / "speech-edges.epub",
        title="语音边界之书",
        author="语音作者",
        uid="sonbook-speech-edges",
        chapters=[
            {
                "title": "语音边界",
                "paragraphs": [
                    "——",
                    "建议将摄取量从28%增加到48%。",
                    "气温只有3.5℃。",
                    "体重5kg，喝10ml水，吃100mg药。",
                    "把手机放远一点——这些改变很有效。",
                    "（这一点，很多医生都反复提醒过。）",
                    "他说：“今天很好。”",
                ],
            }
        ],
    )
    (FIXTURE_DIR / "damaged.epub").write_bytes(b"this is definitely not an epub archive")
    (FIXTURE_DIR / "notes.txt").write_text("这个文件不是 EPUB。\n", encoding="utf-8")


def build_auto_scroll_epub() -> None:
    long_sentence = "这段文字很长很长" * 120 + "。"
    build_epub(
        FIXTURE_DIR / "auto-scroll.epub",
        title="自动滚动之书",
        author="滚动作者",
        uid="sonbook-auto-scroll",
        chapters=[
            {
                "title": "滚动一章",
                "paragraphs": [
                    long_sentence,
                    "第二句。",
                    long_sentence,
                    "第四句。",
                    long_sentence,
                    "第六句。",
                    "结尾段落。",
                ],
            }
        ],
    )


if __name__ == "__main__":
    main()
