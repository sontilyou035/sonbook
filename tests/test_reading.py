def test_chapter_content_is_organized_as_paragraphs_and_sentences(
    client, upload, wait_for_import
):
    response = upload(client, "first-book.epub")
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready", book
    book_id = book["id"]

    chapters_response = client.get(f"/api/books/{book_id}/chapters")
    assert chapters_response.status_code == 200
    summaries = chapters_response.json()["chapters"]
    assert [(chapter["ordinal"], chapter["title"]) for chapter in summaries] == [
        (0, "第一章 开始"),
        (1, "第二章 继续"),
    ]
    assert summaries[0]["paragraphCount"] == 33
    assert summaries[0]["sentenceCount"] == 37
    assert summaries[1]["paragraphCount"] == 1
    assert summaries[1]["sentenceCount"] == 2

    chapter_response = client.get(f"/api/books/{book_id}/chapters/0")
    assert chapter_response.status_code == 200, chapter_response.text
    chapter = chapter_response.json()
    assert chapter["bookId"] == book_id
    assert chapter["ordinal"] == 0
    assert chapter["title"] == "第一章 开始"

    paragraphs = chapter["paragraphs"]
    assert paragraphs[0]["text"] == "这是第一句。这是第二句！"
    assert [sentence["text"] for sentence in paragraphs[0]["sentences"]] == [
        "这是第一句。",
        "这是第二句！",
    ]
    assert [sentence["text"] for sentence in paragraphs[1]["sentences"]] == [
        "他说：“今天很好。”",
        "然后离开了。",
    ]
    assert [sentence["text"] for sentence in paragraphs[2]["sentences"]] == [
        "圆周率是 3.14，不是句号。",
        "English sentence.",
        "Another one!",
    ]

    all_sentences = [
        sentence for paragraph in paragraphs for sentence in paragraph["sentences"]
    ]
    assert [sentence["ordinal"] for sentence in all_sentences] == list(range(37))
    assert all_sentences[0]["id"] == f"{book_id}:0:0"
    assert all_sentences[4]["id"] == f"{book_id}:0:4"
    assert all_sentences[6]["text"] == "Another one!"
    for paragraph in paragraphs:
        for sentence in paragraph["sentences"]:
            assert (
                paragraph["text"][sentence["startOffset"] : sentence["endOffset"]]
                == sentence["text"]
            )

    second_chapter = client.get(f"/api/books/{book_id}/chapters/1").json()
    assert second_chapter["title"] == "第二章 继续"
    assert [sentence["text"] for sentence in second_chapter["paragraphs"][0]["sentences"]] == [
        "这是第二章的内容。",
        "不应和第一章同时出现。",
    ]

    assert client.get(f"/api/books/{book_id}/chapters/0").json() == chapter
    assert client.get(f"/api/books/{book_id}/chapters/99").status_code == 404


def test_chapter_animation_is_available_only_when_present(
    client, upload, wait_for_import, server
):
    response = upload(client, "first-book.epub")
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    book_id = book["id"]

    missing = client.get(f"/api/books/{book_id}/chapters/0/animation")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "这一章还没有动画"

    animation_dir = server.data_dir / "animations" / book_id
    animation_dir.mkdir(parents=True)
    (animation_dir / "0.html").write_text(
        "<!doctype html><html><body><p>测试动画</p></body></html>",
        encoding="utf-8",
    )

    response = client.get(f"/api/books/{book_id}/chapters/0/animation")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "测试动画" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert client.get(f"/api/books/{book_id}/chapters/99/animation").status_code == 404
