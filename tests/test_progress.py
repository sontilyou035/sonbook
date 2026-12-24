from __future__ import annotations

import httpx


def _ready_book(client, upload, wait_for_import, filename="first-book.epub"):
    response = upload(client, filename)
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready", book
    return book


def _get_progress(client: httpx.Client, book_id: str) -> httpx.Response:
    return client.get(f"/api/books/{book_id}/progress")


def _put_progress(
    client: httpx.Client,
    book_id: str,
    chapter_ordinal: int,
    sentence_ordinal: int,
    offset_ms: int,
) -> httpx.Response:
    return client.put(
        f"/api/books/{book_id}/progress",
        json={
            "chapterOrdinal": chapter_ordinal,
            "sentenceOrdinal": sentence_ordinal,
            "offsetMs": offset_ms,
        },
    )


def test_progress_is_saved_read_back_and_shown_by_book_and_library(
    client, upload, wait_for_import
):
    book = _ready_book(client, upload, wait_for_import)
    book_id = book["id"]

    empty = _get_progress(client, book_id)
    assert empty.status_code == 200, empty.text
    assert empty.json() == {
        "bookId": book_id,
        "chapterOrdinal": None,
        "chapterTitle": None,
        "sentenceOrdinal": None,
        "offsetMs": None,
        "updatedAt": None,
    }

    saved = _put_progress(client, book_id, 1, 0, 400)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["bookId"] == book_id
    assert body["chapterOrdinal"] == 1
    assert body["chapterTitle"] == "第二章 继续"
    assert body["sentenceOrdinal"] == 0
    assert body["offsetMs"] == 400
    assert isinstance(body["updatedAt"], str) and body["updatedAt"]

    assert _get_progress(client, book_id).json() == body
    assert client.get(f"/api/books/{book_id}").json()["progress"] == body
    library = client.get("/api/books").json()["books"]
    assert [item["id"] for item in library] == [book_id]
    assert library[0]["progress"] == body

    changed = _put_progress(client, book_id, 0, 2, 250)
    assert changed.status_code == 200, changed.text
    changed_body = changed.json()
    assert changed_body["chapterOrdinal"] == 0
    assert changed_body["chapterTitle"] == "第一章 开始"
    assert changed_body["sentenceOrdinal"] == 2
    assert changed_body["offsetMs"] == 250
    assert _get_progress(client, book_id).json() == changed_body


def test_progress_survives_a_service_restart(
    server_factory, tmp_path, upload, wait_for_import
):
    data_dir = tmp_path / "progress-persistence"
    first = server_factory(data_dir)
    with httpx.Client(base_url=first.base_url, timeout=15.0) as client:
        book = _ready_book(client, upload, wait_for_import)
        saved = _put_progress(client, book["id"], 1, 0, 700)
        assert saved.status_code == 200, saved.text
        before = saved.json()
    first.stop()

    second = server_factory(data_dir)
    with httpx.Client(base_url=second.base_url, timeout=15.0) as client:
        assert _get_progress(client, book["id"]).json() == before
        books = client.get("/api/books").json()["books"]
        assert books[0]["progress"] == before
        resumed = client.get(
            f"/api/books/{book['id']}/chapters/1/playback",
            params={
                "from": before["sentenceOrdinal"],
                "offsetMs": before["offsetMs"],
            },
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["sentenceId"].endswith(":1:0")


def test_progress_is_independent_for_each_book(
    client, upload, wait_for_import
):
    first = _ready_book(client, upload, wait_for_import, "first-book.epub")
    second = _ready_book(client, upload, wait_for_import, "second-book.epub")

    first_saved = _put_progress(client, first["id"], 1, 0, 250)
    second_saved = _put_progress(client, second["id"], 0, 0, 900)
    assert first_saved.status_code == 200, first_saved.text
    assert second_saved.status_code == 200, second_saved.text

    first_body = first_saved.json()
    second_body = second_saved.json()
    assert first_body["chapterOrdinal"] == 1
    assert second_body["chapterOrdinal"] == 0
    assert _get_progress(client, first["id"]).json() == first_body
    assert _get_progress(client, second["id"]).json() == second_body

    updated_first = _put_progress(client, first["id"], 0, 1, 100)
    assert updated_first.status_code == 200, updated_first.text
    assert _get_progress(client, first["id"]).json() == updated_first.json()
    assert _get_progress(client, second["id"]).json() == second_body

    library = {
        item["id"]: item
        for item in client.get("/api/books").json()["books"]
    }
    assert library[first["id"]]["progress"] == updated_first.json()
    assert library[second["id"]]["progress"] == second_body


def test_progress_rejects_unknown_book_chapter_or_sentence(
    client, upload, wait_for_import
):
    book = _ready_book(client, upload, wait_for_import)

    assert _put_progress(client, "nope", 0, 0, 0).status_code == 404
    assert _get_progress(client, "nope").status_code == 404

    missing_chapter = _put_progress(client, book["id"], 99, 0, 0)
    assert missing_chapter.status_code == 404
    assert missing_chapter.json()["detail"] == "找不到这一章"

    missing_sentence = _put_progress(client, book["id"], 0, 999, 0)
    assert missing_sentence.status_code == 404
    assert missing_sentence.json()["detail"] == "找不到这个句子"

    assert _put_progress(client, book["id"], 0, 0, -1).status_code == 422
