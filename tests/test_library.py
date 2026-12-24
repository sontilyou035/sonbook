def test_upload_epub_prepares_a_readable_book_with_cover(client, upload, wait_for_import):
    response = upload(client, "first-book.epub")
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["title"] == "测试之书"
    assert created["status"] == "importing"

    book = wait_for_import(client, created["id"])
    assert book["status"] == "ready", book
    assert book["title"] == "测试之书"
    assert book["author"] == "测试作者"
    assert book["coverUrl"] == f"/api/books/{book['id']}/cover"
    assert book["chapterCount"] == 2

    library = client.get("/api/books")
    assert library.status_code == 200
    assert [item["id"] for item in library.json()["books"]] == [book["id"]]

    cover = client.get(book["coverUrl"])
    assert cover.status_code == 200
    assert cover.headers["content-type"].startswith("image/png")
    assert cover.content.startswith(b"\x89PNG\r\n\x1a\n")


def test_library_holds_multiple_books(client, upload, wait_for_import):
    first = upload(client, "first-book.epub")
    assert first.status_code == 201, first.text
    assert wait_for_import(client, first.json()["id"])["status"] == "ready"

    second = upload(client, "second-book.epub")
    assert second.status_code == 201, second.text
    assert wait_for_import(client, second.json()["id"])["status"] == "ready"

    books = client.get("/api/books").json()["books"]
    assert {book["title"] for book in books} == {"测试之书", "另一本书"}
    assert len(books) == 2
    assert all(book["status"] == "ready" for book in books)
    assert {book["chapterCount"] for book in books} == {1, 2}


def test_duplicate_upload_does_not_add_a_second_book(client, upload, wait_for_import):
    first = upload(client, "first-book.epub")
    assert first.status_code == 201, first.text
    original = wait_for_import(client, first.json()["id"])

    duplicate = upload(client, "first-book.epub")
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["id"] == original["id"]
    assert duplicate.json()["title"] == "测试之书"

    books = client.get("/api/books").json()["books"]
    assert [book["id"] for book in books] == [original["id"]]
