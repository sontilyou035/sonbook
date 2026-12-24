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
    return (
        XHTML_HEAD.format(title=html.escape(title))
        + f"<h1>{html.escape(title)}</h1>{body}\n  </body>\n</html>\n"
    ).encode("utf-8")


def build_epub(
    path: Path,
    title: str,
    author: str,
    chapters: list[dict[str, object]],
    cover_png: bytes | None = None,
    uid: str = "sonbook-test-book",
) -> None:
    chapter_items: list[str] = []
    chapter_spine: list[str] = []
    nav_points: list[str] = []
    extra_files: list[tuple[str, bytes]] = []

    for index, chapter in enumerate(chapters, start=1):
        item_id = f"chapter{index}"
        href = f"chapter{index}.xhtml"
        chapter_items.append(
            f'<item id="{item_id}" href="{href}" media-type="application/xhtml+xml"/>'
        )
        chapter_spine.append(f'<itemref idref="{item_id}"/>')
        chapter_title = str(chapter["title"])
        nav_points.append(
            f'<navPoint id="navPoint-{index}" playOrder="{index}">'
            f"<navLabel><text>{html.escape(chapter_title)}</text></navLabel>"
            f'<content src="{href}"/></navPoint>'
        )
        raw = chapter.get("raw_xhtml")
        if raw is not None:
            data = raw if isinstance(raw, bytes) else str(raw).encode("utf-8")
        else:
            data = chapter_xhtml(chapter_title, list(chapter.get("paragraphs", [])))
        extra_files.append((href, data))

    manifest = [
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        *chapter_items,
    ]
    cover_meta = ""
    if cover_png is not None:
        manifest.insert(0, '<item id="cover-image" href="cover.png" media-type="image/png"/>')
        cover_meta = '<meta name="cover" content="cover-image"/>'
        extra_files.append(("cover.png", cover_png))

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
    (FIXTURE_DIR / "damaged.epub").write_bytes(b"this is definitely not an epub archive")
    (FIXTURE_DIR / "notes.txt").write_text("这个文件不是 EPUB。\n", encoding="utf-8")


if __name__ == "__main__":
    main()
