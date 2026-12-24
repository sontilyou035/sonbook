from pathlib import Path

SAMPLE_BOOK = Path(__file__).resolve().parents[1] / "疗愈的饮食与断食.epub"


def test_chapters_are_grouped_by_the_epub_toc(client, upload, wait_for_import):
    response = upload(client, "toc-grouped.epub")
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready", book
    assert book["chapterCount"] == 2
    book_id = book["id"]

    chapters_response = client.get(f"/api/books/{book_id}/chapters")
    assert chapters_response.status_code == 200, chapters_response.text
    summaries = chapters_response.json()["chapters"]
    assert [(chapter["ordinal"], chapter["title"]) for chapter in summaries] == [
        (0, "第一章 开篇"),
        (1, "第二章 收尾"),
    ]

    first_chapter = client.get(f"/api/books/{book_id}/chapters/0").json()
    assert first_chapter["title"] == "第一章 开篇"
    assert [paragraph["text"] for paragraph in first_chapter["paragraphs"]] == [
        "第一章第一段。",
        "第一章第二段。",
        "第一章节外小节",
        "续篇内容。",
    ]

    second_chapter = client.get(f"/api/books/{book_id}/chapters/1").json()
    assert second_chapter["title"] == "第二章 收尾"
    assert [paragraph["text"] for paragraph in second_chapter["paragraphs"]] == [
        "第二章内容。"
    ]


def test_chapter_images_are_ordered_and_served(client, upload, wait_for_import):
    response = upload(client, "illustrated.epub")
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready", book
    book_id = book["id"]

    chapter = client.get(f"/api/books/{book_id}/chapters/0").json()
    assert [paragraph["text"] for paragraph in chapter["paragraphs"]] == [
        "段落文字。这里有两句。",
        "图后文字。",
        "先有文字",
        "后有文字。",
        "带脚注的句子[1]后续文字。",
        "[1] 这是脚注的说明文字。",
    ]

    blocks = chapter["blocks"]
    assert [block["type"] for block in blocks] == [
        "paragraph",
        "image",
        "paragraph",
        "paragraph",
        "image",
        "paragraph",
        "paragraph",
        "paragraph",
    ]
    paragraph_ordinals = [
        block["paragraphOrdinal"]
        for block in blocks
        if block["type"] == "paragraph"
    ]
    assert paragraph_ordinals == list(range(6))

    images = [block for block in blocks if block["type"] == "image"]
    assert [image["alt"] for image in images] == ["示意图一", "示意图二"]
    assert all(
        image["src"].startswith(f"/api/books/{book_id}/images/")
        for image in images
    )
    assert images[0]["src"] != images[1]["src"]
    for image in images:
        asset = client.get(image["src"])
        assert asset.status_code == 200, asset.text
        assert asset.headers["content-type"] == "image/png"
        assert asset.content.startswith(b"\x89PNG\r\n\x1a\n")

    sentences = [
        sentence
        for paragraph in chapter["paragraphs"]
        for sentence in paragraph["sentences"]
    ]
    assert [sentence["ordinal"] for sentence in sentences] == list(range(len(sentences)))
    assert all(sentence["id"].startswith(f"{book_id}:0:") for sentence in sentences)


def test_footnote_marker_and_text_remain_in_sentences(
    client, upload, wait_for_import
):
    response = upload(client, "illustrated.epub")
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready", book

    chapter = client.get(f"/api/books/{book['id']}/chapters/0").json()
    sentence_texts = [
        sentence["text"]
        for paragraph in chapter["paragraphs"]
        for sentence in paragraph["sentences"]
    ]
    assert "带脚注的句子[1]后续文字。" in sentence_texts
    assert "[1] 这是脚注的说明文字。" in sentence_texts


def test_real_sample_book_uses_its_toc_images_and_footnotes(client, wait_for_import):
    with SAMPLE_BOOK.open("rb") as handle:
        response = client.post(
            "/api/books",
            files={"file": (SAMPLE_BOOK.name, handle, "application/epub+zip")},
        )
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready", book
    book_id = book["id"]
    assert book["chapterCount"] == 59

    chapters = client.get(f"/api/books/{book_id}/chapters").json()["chapters"]
    assert chapters[0]["title"] == "版权信息"
    assert chapters[-1]["title"] == "结语 从最重的层面进行转化，跟上整体的转变"

    opening = client.get(f"/api/books/{book_id}/chapters/3").json()
    opening_texts = [paragraph["text"] for paragraph in opening["paragraphs"]]
    assert "低脂饮食的诞生" in opening_texts
    assert "01 哪里吃错了？" not in opening_texts

    next_chapter = client.get(f"/api/books/{book_id}/chapters/4").json()
    next_texts = [paragraph["text"] for paragraph in next_chapter["paragraphs"]]
    assert "低脂饮食的诞生" not in next_texts
    images = [block for block in next_chapter["blocks"] if block["type"] == "image"]
    assert images
    asset = client.get(images[0]["src"])
    assert asset.status_code == 200, asset.text
    assert asset.headers["content-type"] == "image/jpeg"
    assert asset.content.startswith(b"\xff\xd8")

    footnotes = client.get(f"/api/books/{book_id}/chapters/5").json()
    footnote_texts = [
        sentence["text"]
        for paragraph in footnotes["paragraphs"]
        for sentence in paragraph["sentences"]
    ]
    assert any("[1]" in text for text in footnote_texts)
