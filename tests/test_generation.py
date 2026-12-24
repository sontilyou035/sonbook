from __future__ import annotations

from collections import Counter
import time
import threading

import httpx
import pytest


def _wait_for_generation(
    client: httpx.Client,
    book_id: str,
    expected,
    timeout: float = 20.0,
) -> dict:
    deadline = time.monotonic() + timeout
    last: dict | None = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/books/{book_id}/generation")
        assert response.status_code == 200, response.text
        last = response.json()
        if expected(last):
            return last
        time.sleep(0.02)
    raise AssertionError(f"generation for {book_id} did not settle; last={last!r}")


def _wait_for_stable_generation(
    client: httpx.Client,
    book_id: str,
    *,
    stable_for: float = 1.0,
    timeout: float = 20.0,
) -> dict:
    """Wait until background progress stops changing (in-flight work finished)."""
    deadline = time.monotonic() + timeout
    last_generated: int | None = None
    stable_since = time.monotonic()
    last: dict | None = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/books/{book_id}/generation")
        assert response.status_code == 200, response.text
        last = response.json()
        generated = last["generated"]
        if generated == last_generated:
            if time.monotonic() - stable_since >= stable_for:
                return last
        else:
            last_generated = generated
            stable_since = time.monotonic()
        time.sleep(0.05)
    raise AssertionError(
        f"generation for {book_id} did not stabilize; last={last!r}"
    )


def test_upload_queues_the_whole_book_and_reports_generation_status(
    client, upload, wait_for_import, server, tts_calls
):
    response = upload(client, "second-book.epub")
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready"

    status = _wait_for_generation(
        client, book["id"], lambda value: value["status"] == "completed"
    )
    assert status["bookId"] == book["id"]
    assert status["paused"] is False
    assert status["total"] == 1
    assert status["generated"] == 1
    assert status["failed"] == 0
    assert status["pending"] == 0

    synthesized = [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ]
    assert synthesized == ["另一本书的正文。"]

    # The background work fed the cache: a foreground request is a cache hit.
    sentence = client.get(f"/api/books/{book['id']}/chapters/0").json()[
        "paragraphs"
    ][0]["sentences"][0]
    playback = client.get(
        f"/api/books/{book['id']}/chapters/0/playback",
        params={"from": sentence["ordinal"]},
    )
    assert playback.status_code == 200, playback.text
    assert [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ] == ["另一本书的正文。"]


def test_pause_stops_only_background_work_and_resume_continues_the_queue(
    server_factory, upload, wait_for_import, tts_calls
):
    server = server_factory(env={"SONBOOK_STUB_TTS_DELAY_MS": "400"})
    with httpx.Client(base_url=server.base_url, timeout=30.0) as client:
        response = upload(client, "toc-grouped.epub")
        book = wait_for_import(client, response.json()["id"])
        assert book["status"] == "ready"

        paused = client.post(f"/api/books/{book['id']}/generation/pause")
        assert paused.status_code == 200, paused.text
        assert paused.json()["status"] == "paused"
        assert paused.json()["paused"] is True

        # Let any sentence already in flight finish, then prove the queue is
        # really stopped.
        time.sleep(0.7)
        before = [
            event["text"]
            for event in tts_calls(server.data_dir)
            if event["event"] == "synthesize"
        ]
        generated_before = client.get(
            f"/api/books/{book['id']}/generation"
        ).json()["generated"]
        time.sleep(0.8)
        after = [
            event["text"]
            for event in tts_calls(server.data_dir)
            if event["event"] == "synthesize"
        ]
        assert after == before
        assert (
            client.get(f"/api/books/{book['id']}/generation").json()[
                "generated"
            ]
            == generated_before
        )

        # A foreground request still synthesizes while the background queue
        # is paused, and does not restart the queue.
        chapter = client.get(f"/api/books/{book['id']}/chapters/1").json()
        target = chapter["paragraphs"][0]["sentences"][0]
        playback = client.get(
            f"/api/books/{book['id']}/chapters/1/playback",
            params={"from": target["ordinal"]},
        )
        assert playback.status_code == 200, playback.text
        synthesized = [
            event["text"]
            for event in tts_calls(server.data_dir)
            if event["event"] == "synthesize"
        ]
        assert synthesized == [*before, target["text"]]
        assert (
            client.get(f"/api/books/{book['id']}/generation").json()["status"]
            == "paused"
        )
        time.sleep(0.6)
        assert [
            event["text"]
            for event in tts_calls(server.data_dir)
            if event["event"] == "synthesize"
        ] == synthesized

        resumed = client.post(f"/api/books/{book['id']}/generation/resume")
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["status"] == "generating"
        completed = _wait_for_generation(
            client,
            book["id"],
            lambda value: value["status"] == "completed",
            timeout=30.0,
        )
        # Four sentence paragraphs plus the subheading paragraph of chapter 1.
        assert completed["generated"] == completed["total"] == 5


def _synthesized_texts(tts_calls, data_dir) -> list[str]:
    return [
        event["text"]
        for event in tts_calls(data_dir)
        if event["event"] == "synthesize"
    ]


def test_background_queue_prioritizes_the_listened_chapter_then_same_book_then_other_books(
    server_factory, tmp_path, upload, wait_for_import, tts_calls
):
    data_dir = tmp_path / "generation-priority"
    setup = server_factory(
        data_dir, env={"SONBOOK_BACKGROUND_GENERATION": "off"}
    )
    with httpx.Client(base_url=setup.base_url, timeout=30.0) as client:
        first = wait_for_import(
            client, upload(client, "toc-grouped.epub").json()["id"]
        )
        second = wait_for_import(
            client, upload(client, "second-book.epub").json()["id"]
        )
        saved = client.put(
            f"/api/books/{first['id']}/progress",
            json={
                "chapterOrdinal": 1,
                "sentenceOrdinal": 0,
                "offsetMs": 0,
            },
        )
        assert saved.status_code == 200, saved.text
        assert _synthesized_texts(tts_calls, data_dir) == []
    setup.stop()

    running = server_factory(data_dir)
    with httpx.Client(base_url=running.base_url, timeout=30.0) as client:
        _wait_for_generation(
            client, first["id"], lambda value: value["status"] == "completed"
        )
        _wait_for_generation(
            client, second["id"], lambda value: value["status"] == "completed"
        )

    assert _synthesized_texts(tts_calls, data_dir) == [
        # The chapter currently being listened to comes first.
        "第二章内容。",
        # Then the rest of the same book, before any other book.
        "第一章第一段。",
        "第一章第二段。",
        "第一章节外小节",
        "续篇内容。",
        # Only then the other book.
        "另一本书的正文。",
    ]


def test_later_chapters_of_the_listened_book_come_before_other_books(
    server_factory, tmp_path, upload, wait_for_import, tts_calls
):
    data_dir = tmp_path / "generation-later-chapters"
    setup = server_factory(
        data_dir, env={"SONBOOK_BACKGROUND_GENERATION": "off"}
    )
    with httpx.Client(base_url=setup.base_url, timeout=30.0) as client:
        first = wait_for_import(
            client, upload(client, "toc-grouped.epub").json()["id"]
        )
        second = wait_for_import(
            client, upload(client, "second-book.epub").json()["id"]
        )
        saved = client.put(
            f"/api/books/{first['id']}/progress",
            json={
                "chapterOrdinal": 0,
                "sentenceOrdinal": 0,
                "offsetMs": 0,
            },
        )
        assert saved.status_code == 200, saved.text
    setup.stop()

    running = server_factory(data_dir)
    with httpx.Client(base_url=running.base_url, timeout=30.0) as client:
        _wait_for_generation(
            client, first["id"], lambda value: value["status"] == "completed"
        )
        _wait_for_generation(
            client, second["id"], lambda value: value["status"] == "completed"
        )

    assert _synthesized_texts(tts_calls, data_dir) == [
        "第一章第一段。",
        "第一章第二段。",
        "第一章节外小节",
        "续篇内容。",
        "第二章内容。",
        "另一本书的正文。",
    ]


def _wait_for_stub_text(tts_calls, data_dir, text: str, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if text in _synthesized_texts(tts_calls, data_dir):
            return
        time.sleep(0.01)
    raise AssertionError(f"stub never synthesized {text!r}")


def _synthesis_started_at(tts_calls, data_dir, text: str) -> float:
    for event in tts_calls(data_dir):
        if event["event"] == "synthesize" and event["text"] == text:
            return float(event["at"])
    raise AssertionError(f"stub never synthesized {text!r}")


def test_user_click_outranks_a_next_block_prefetch(
    server_factory, upload, wait_for_import, tts_calls
):
    server = server_factory(
        env={
            "SONBOOK_BACKGROUND_GENERATION": "off",
            "SONBOOK_STUB_TTS_DELAY_MS": "400",
        }
    )
    with httpx.Client(base_url=server.base_url, timeout=30.0) as client:
        book = wait_for_import(
            client, upload(client, "toc-grouped.epub").json()["id"]
        )
        base = server.base_url

        prefetch_result: list[int] = []

        def prefetch():
            with httpx.Client(base_url=base, timeout=30.0) as own:
                response = own.get(
                    f"/api/books/{book['id']}/chapters/0/playback",
                    params={
                        "from": 0,
                        "maxMs": 60000,
                        "priority": "prefetch",
                    },
                )
                prefetch_result.append(response.status_code)

        worker = threading.Thread(target=prefetch)
        worker.start()
        _wait_for_stub_text(tts_calls, server.data_dir, "第一章第一段。")

        user = client.get(
            f"/api/books/{book['id']}/chapters/1/playback",
            params={"from": 0, "priority": "user"},
        )
        assert user.status_code == 200, user.text
        worker.join(timeout=30)
        assert prefetch_result == [200]

    assert _synthesized_texts(tts_calls, server.data_dir) == [
        "第一章第一段。",
        "第二章内容。",
        "第一章第二段。",
        "第一章节外小节",
        "续篇内容。",
    ]


def test_user_click_outranks_the_background_queue(
    server_factory, upload, wait_for_import, tts_calls
):
    server = server_factory(env={"SONBOOK_STUB_TTS_DELAY_MS": "500"})
    with httpx.Client(base_url=server.base_url, timeout=30.0) as client:
        book = wait_for_import(
            client, upload(client, "toc-grouped.epub").json()["id"]
        )
        _wait_for_stub_text(tts_calls, server.data_dir, "第一章第一段。")

        user = client.get(
            f"/api/books/{book['id']}/chapters/1/playback",
            params={"from": 0},
        )
        assert user.status_code == 200, user.text

        _wait_for_generation(
            client,
            book["id"],
            lambda value: value["status"] == "completed",
            timeout=30.0,
        )

    assert _synthesized_texts(tts_calls, server.data_dir) == [
        "第一章第一段。",
        "第二章内容。",
        "第一章第二段。",
        "第一章节外小节",
        "续篇内容。",
    ]


def test_user_click_does_not_wait_for_the_background_sentence_in_flight(
    server_factory, upload, wait_for_import, tts_calls
):
    server = server_factory(env={"SONBOOK_STUB_TTS_DELAY_MS": "2000"})
    with httpx.Client(base_url=server.base_url, timeout=30.0) as client:
        book = wait_for_import(
            client, upload(client, "toc-grouped.epub").json()["id"]
        )
        _wait_for_stub_text(tts_calls, server.data_dir, "第一章第一段。")
        background_started = _synthesis_started_at(
            tts_calls, server.data_dir, "第一章第一段。"
        )

        started = time.monotonic()
        user = client.get(
            f"/api/books/{book['id']}/chapters/1/playback",
            params={"from": 0, "priority": "user"},
        )
        elapsed = time.monotonic() - started
        assert user.status_code == 200, user.text
        user_started = _synthesis_started_at(
            tts_calls, server.data_dir, "第二章内容。"
        )

    # The background sentence sleeps for 2s after logging its start. The
    # foreground sentence must start while it is still being synthesized, not
    # after it finishes, and the whole click must not wait two full delays.
    assert user_started - background_started < 1.5
    assert elapsed < 3.5


def test_generation_queue_pause_state_and_progress_survive_restart(
    server_factory, tmp_path, upload, wait_for_import, tts_calls
):
    data_dir = tmp_path / "generation-restart"
    first = server_factory(
        data_dir, env={"SONBOOK_STUB_TTS_DELAY_MS": "500"}
    )
    with httpx.Client(base_url=first.base_url, timeout=30.0) as client:
        book = wait_for_import(
            client, upload(client, "toc-grouped.epub").json()["id"]
        )
        _wait_for_generation(
            client, book["id"], lambda value: value["generated"] >= 1
        )
        paused = client.post(f"/api/books/{book['id']}/generation/pause")
        assert paused.status_code == 200, paused.text
        # Pause stops the queue, not a sentence already being synthesized;
        # wait for the in-flight work to settle before snapshotting.
        before = _wait_for_stable_generation(client, book["id"])
        assert before["status"] == "paused"
        assert 0 < before["generated"] < before["total"]
        synthesized_before = _synthesized_texts(tts_calls, data_dir)
    first.stop()

    second = server_factory(data_dir)
    with httpx.Client(base_url=second.base_url, timeout=30.0) as client:
        restored = client.get(f"/api/books/{book['id']}/generation").json()
        assert restored["status"] == "paused"
        assert restored["generated"] == before["generated"]
        time.sleep(0.5)
        assert _synthesized_texts(tts_calls, data_dir) == synthesized_before

        resumed = client.post(f"/api/books/{book['id']}/generation/resume")
        assert resumed.status_code == 200, resumed.text
        completed = _wait_for_generation(
            client,
            book["id"],
            lambda value: value["status"] == "completed",
        )
        assert completed["generated"] == completed["total"] == 5

    counts = Counter(_synthesized_texts(tts_calls, data_dir))
    assert set(counts.values()) == {1}
    assert set(counts) == {
        "第一章第一段。",
        "第一章第二段。",
        "第一章节外小节",
        "续篇内容。",
        "第二章内容。",
    }


def test_saving_progress_to_another_chapter_reprioritizes_the_queue(
    server_factory, upload, wait_for_import, tts_calls
):
    server = server_factory(env={"SONBOOK_STUB_TTS_DELAY_MS": "500"})
    with httpx.Client(base_url=server.base_url, timeout=30.0) as client:
        book = wait_for_import(
            client, upload(client, "toc-grouped.epub").json()["id"]
        )
        _wait_for_stub_text(tts_calls, server.data_dir, "第一章第一段。")
        saved = client.put(
            f"/api/books/{book['id']}/progress",
            json={
                "chapterOrdinal": 1,
                "sentenceOrdinal": 0,
                "offsetMs": 0,
            },
        )
        assert saved.status_code == 200, saved.text
        _wait_for_generation(
            client,
            book["id"],
            lambda value: value["status"] == "completed",
            timeout=30.0,
        )

    assert _synthesized_texts(tts_calls, server.data_dir) == [
        "第一章第一段。",
        "第二章内容。",
        "第一章第二段。",
        "第一章节外小节",
        "续篇内容。",
    ]


def test_opening_a_chapter_reprioritizes_the_queue_without_changing_progress(
    server_factory, tmp_path, upload, wait_for_import, tts_calls
):
    data_dir = tmp_path / "generation-viewed-chapter"
    setup = server_factory(
        data_dir, env={"SONBOOK_BACKGROUND_GENERATION": "off"}
    )
    with httpx.Client(base_url=setup.base_url, timeout=30.0) as client:
        book = wait_for_import(
            client, upload(client, "toc-grouped.epub").json()["id"]
        )
        saved = client.put(
            f"/api/books/{book['id']}/progress",
            json={
                "chapterOrdinal": 0,
                "sentenceOrdinal": 1,
                "offsetMs": 300,
            },
        )
        assert saved.status_code == 200, saved.text
        progress_before = saved.json()

        viewed = client.put(
            f"/api/books/{book['id']}/view",
            json={"chapterOrdinal": 1},
        )
        assert viewed.status_code == 200, viewed.text
        assert viewed.json()["chapterOrdinal"] == 1
        assert client.put(
            f"/api/books/{book['id']}/view",
            json={"chapterOrdinal": 99},
        ).status_code == 404
        assert client.put(
            "/api/books/nope/view",
            json={"chapterOrdinal": 0},
        ).status_code == 404
        assert (
            client.put(
                f"/api/books/{book['id']}/view",
                json={"chapterOrdinal": -1},
            ).status_code
            == 422
        )
        # Viewing a chapter is only a generation hint; the resume position is
        # still the listening progress.
        assert client.get(f"/api/books/{book['id']}/progress").json() == progress_before
    setup.stop()

    running = server_factory(data_dir)
    with httpx.Client(base_url=running.base_url, timeout=30.0) as client:
        _wait_for_generation(
            client, book["id"], lambda value: value["status"] == "completed"
        )
        assert client.get(f"/api/books/{book['id']}/progress").json() == progress_before

    assert _synthesized_texts(tts_calls, data_dir) == [
        # The viewed chapter wins even though the saved listening progress is
        # in chapter 0.
        "第二章内容。",
        # Then the earlier chapter, starting at the saved listened sentence.
        "第一章第二段。",
        "第一章节外小节",
        "续篇内容。",
        "第一章第一段。",
    ]


def test_background_failure_is_recorded_and_retried(
    server_factory, upload, wait_for_import, tts_calls
):
    server = server_factory(
        env={
            "SONBOOK_STUB_TTS_FAIL_FIRST": "另一本书的正文。",
            "SONBOOK_STUB_TTS_FAIL_TIMES": "2",
        }
    )
    with httpx.Client(base_url=server.base_url, timeout=30.0) as client:
        book = wait_for_import(
            client, upload(client, "second-book.epub").json()["id"]
        )
        failed = _wait_for_generation(
            client, book["id"], lambda value: value["failed"] == 1
        )
        assert failed["status"] == "generating"
        assert failed["generated"] == 0
        assert "stub 合成失败" in (failed["lastError"] or "")

        completed = _wait_for_generation(
            client,
            book["id"],
            lambda value: value["status"] == "completed",
            timeout=30.0,
        )
        assert completed["generated"] == completed["total"] == 1
        assert completed["failed"] == 0
        assert completed["lastError"] is None

    attempts = [
        event["ok"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize" and event["text"] == "另一本书的正文。"
    ]
    assert attempts == [False, False, True]
