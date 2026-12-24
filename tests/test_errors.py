def test_unsupported_file_shows_a_clear_error_and_keeps_the_library(
    client, upload, wait_for_import
):
    valid = upload(client, "first-book.epub")
    assert valid.status_code == 201, valid.text
    book = wait_for_import(client, valid.json()["id"])
    assert book["status"] == "ready"

    response = upload(client, "notes.txt", content_type="text/plain")
    assert response.status_code == 415
    assert "EPUB" in response.json()["detail"]

    books = client.get("/api/books").json()["books"]
    assert [item["id"] for item in books] == [book["id"]]
    assert client.get(f"/api/books/{book['id']}/chapters/0").status_code == 200


def test_damaged_epub_shows_a_clear_error_and_keeps_the_library(
    client, upload, wait_for_import
):
    valid = upload(client, "first-book.epub")
    assert valid.status_code == 201, valid.text
    book = wait_for_import(client, valid.json()["id"])
    assert book["status"] == "ready"

    response = upload(client, "damaged.epub")
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "EPUB" in detail and "损坏" in detail

    books = client.get("/api/books").json()["books"]
    assert [item["id"] for item in books] == [book["id"]]
    assert client.get(f"/api/books/{book['id']}/chapters/0").status_code == 200


def test_import_failure_is_reported_and_keeps_other_books_readable(
    client, upload, wait_for_import
):
    valid = upload(client, "first-book.epub")
    assert valid.status_code == 201, valid.text
    good_book = wait_for_import(client, valid.json()["id"])
    assert good_book["status"] == "ready"

    response = upload(client, "malformed-chapter.epub")
    assert response.status_code == 201, response.text
    failed_book = wait_for_import(client, response.json()["id"])
    assert failed_book["status"] == "failed"
    assert failed_book["error"]
    assert "无法解析" in failed_book["error"]

    books = {item["id"]: item for item in client.get("/api/books").json()["books"]}
    assert set(books) == {good_book["id"], failed_book["id"]}
    assert books[good_book["id"]]["status"] == "ready"
    assert books[failed_book["id"]]["status"] == "failed"
    assert client.get(f"/api/books/{good_book['id']}/chapters/0").status_code == 200
