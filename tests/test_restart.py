import httpx
import pytest


def test_restart_keeps_books_chapters_and_cover(
    server_factory, tmp_path, upload, wait_for_import
):
    data_dir = tmp_path / "restart-data"
    first = server_factory(data_dir)
    original_url = first.base_url
    assert original_url is not None
    with httpx.Client(base_url=original_url, timeout=15.0) as client:
        response = upload(client, "first-book.epub")
        assert response.status_code == 201, response.text
        book = wait_for_import(client, response.json()["id"])
        assert book["status"] == "ready"
        book_id = book["id"]
        chapter_before = client.get(f"/api/books/{book_id}/chapters/0").json()
        cover_before = client.get(book["coverUrl"])
        assert cover_before.status_code == 200

    first.stop()
    with pytest.raises(httpx.HTTPError):
        httpx.get(f"{original_url}/api/health", timeout=0.5)

    second = server_factory(data_dir)
    assert second.base_url is not None
    with httpx.Client(base_url=second.base_url, timeout=15.0) as client:
        stored = client.get(f"/api/books/{book_id}")
        assert stored.status_code == 200
        assert stored.json()["title"] == "测试之书"
        assert stored.json()["status"] == "ready"
        assert stored.json()["chapterCount"] == 2
        assert client.get(f"/api/books/{book_id}/chapters/0").json() == chapter_before
        cover_after = client.get(stored.json()["coverUrl"])
        assert cover_after.status_code == 200
        assert cover_after.content == cover_before.content
        assert [item["id"] for item in client.get("/api/books").json()["books"]] == [
            book_id
        ]
