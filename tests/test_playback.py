import io
import wave

import httpx
import pytest


def _sentence(chapter: dict, text: str) -> dict:
    for paragraph in chapter["paragraphs"]:
        for sentence in paragraph["sentences"]:
            if sentence["text"] == text:
                return sentence
    raise AssertionError(f"没有找到句子：{text}")


def _playback(client: httpx.Client, book_id: str, ordinal: int):
    return client.get(
        f"/api/books/{book_id}/chapters/0/playback",
        params={"from": ordinal},
    )


def _wav_duration_ms(data: bytes) -> int:
    with wave.open(io.BytesIO(data)) as reader:
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.getframerate() == 24000
        return round(reader.getnframes() * 1000 / reader.getframerate())


def _ready_book(client, upload, wait_for_import) -> tuple[dict, dict]:
    response = upload(client, "first-book.epub")
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready", book
    chapter = client.get(f"/api/books/{book['id']}/chapters/0").json()
    return book, chapter


def test_clicking_a_sentence_returns_playable_audio_and_warms_once(
    client, upload, wait_for_import, server, tts_calls
):
    assert [event["event"] for event in tts_calls(server.data_dir)] == ["warm"]

    book, chapter = _ready_book(client, upload, wait_for_import)
    sentence = _sentence(chapter, "这是第一句。")

    response = _playback(client, book["id"], sentence["ordinal"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sentenceId"] == sentence["id"]
    assert body["audioUrl"].startswith("/api/audio/")
    assert body["timeline"] == [
        {
            "sentenceOrdinal": sentence["ordinal"],
            "startMs": 0,
            "endMs": 1000,
        }
    ]
    assert body["next"] == {"sentenceOrdinal": sentence["ordinal"] + 1, "offsetMs": 0}
    assert body["chapterEnd"] is False

    audio = client.get(body["audioUrl"])
    assert audio.status_code == 200
    assert audio.headers["content-type"].startswith("audio/wav")
    assert audio.content.startswith(b"RIFF")
    assert _wav_duration_ms(audio.content) == 1000

    events = tts_calls(server.data_dir)
    assert [event["event"] for event in events] == ["warm", "synthesize"]
    assert events[1]["text"] == sentence["text"]
    assert events[1]["voice"] == "stub-voice"
    assert events[1]["ok"] is True


def test_model_warms_once_and_every_sentence_uses_one_voice(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(client, upload, wait_for_import)
    for text in ["这是第一句。", "这是第二句！"]:
        sentence = _sentence(chapter, text)
        assert _playback(client, book["id"], sentence["ordinal"]).status_code == 200

    events = tts_calls(server.data_dir)
    assert len([event for event in events if event["event"] == "warm"]) == 1
    synthesized = [event for event in events if event["event"] == "synthesize"]
    assert len(synthesized) == 2
    assert {event["voice"] for event in synthesized} == {"stub-voice"}
    assert {event["engine"] for event in synthesized} == {"stub"}
    assert {event["model"] for event in synthesized} == {"deterministic"}


def test_repeating_a_sentence_reuses_cached_audio_without_resynthesis(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(client, upload, wait_for_import)
    sentence = _sentence(chapter, "这是第一句。")

    first = _playback(client, book["id"], sentence["ordinal"])
    second = _playback(client, book["id"], sentence["ordinal"])
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json()["audioUrl"] == first.json()["audioUrl"]
    assert client.get(first.json()["audioUrl"]).content == client.get(
        second.json()["audioUrl"]
    ).content

    synthesized = [
        event
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize" and event["text"] == sentence["text"]
    ]
    assert len(synthesized) == 1


def test_cached_audio_survives_service_restart(
    server_factory, tmp_path, upload, wait_for_import, tts_calls
):
    data_dir = tmp_path / "tts-persistence"
    first = server_factory(data_dir)
    with httpx.Client(base_url=first.base_url, timeout=15.0) as client:
        book, chapter = _ready_book(client, upload, wait_for_import)
        sentence = _sentence(chapter, "这是第一句。")
        before = _playback(client, book["id"], sentence["ordinal"])
        assert before.status_code == 200, before.text
        audio_before = client.get(before.json()["audioUrl"]).content
    first.stop()

    second = server_factory(data_dir)
    with httpx.Client(base_url=second.base_url, timeout=15.0) as client:
        after = _playback(client, book["id"], sentence["ordinal"])
        assert after.status_code == 200, after.text
        assert after.json()["audioUrl"] == before.json()["audioUrl"]
        assert client.get(after.json()["audioUrl"]).content == audio_before

    events = tts_calls(data_dir)
    assert len([event for event in events if event["event"] == "warm"]) == 2
    synthesized = [
        event
        for event in events
        if event["event"] == "synthesize" and event["text"] == sentence["text"]
    ]
    assert len(synthesized) == 1


def test_synthesis_failure_is_reported_for_the_sentence_and_retry_succeeds(
    server_factory, upload, wait_for_import, tts_calls
):
    server = server_factory(env={"SONBOOK_STUB_TTS_FAIL_FIRST": "然后离开了。"})
    with httpx.Client(base_url=server.base_url, timeout=15.0) as client:
        book, chapter = _ready_book(client, upload, wait_for_import)
        sentence = _sentence(chapter, "然后离开了。")

        first = _playback(client, book["id"], sentence["ordinal"])
        assert first.status_code == 500
        assert "朗读失败" in first.json()["detail"]

        retry = _playback(client, book["id"], sentence["ordinal"])
        assert retry.status_code == 200, retry.text
        assert _wav_duration_ms(client.get(retry.json()["audioUrl"]).content) == 1000

    attempts = [
        event
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize" and event["text"] == sentence["text"]
    ]
    assert [event["ok"] for event in attempts] == [False, True]


def test_playback_rejects_an_unknown_sentence(
    client, upload, wait_for_import
):
    book, _chapter = _ready_book(client, upload, wait_for_import)
    missing = _playback(client, book["id"], 999)
    assert missing.status_code == 404
    assert client.get("/api/books/nope/chapters/0/playback").status_code == 404
    assert client.get("/api/audio/" + "0" * 64).status_code == 404


def test_missing_local_kokoro_model_fails_startup_with_a_clear_message(
    server_factory, tmp_path
):
    with pytest.raises(RuntimeError) as failure:
        server_factory(
            tmp_path / "missing-model-data",
            env={
                "SONBOOK_TTS_PROVIDER": "kokoro",
                "SONBOOK_TTS_MODEL_DIR": str(tmp_path / "not-the-model"),
            },
        )
    message = str(failure.value)
    assert "Sonbook 无法启动" in message
    assert "SONBOOK_TTS_MODEL_DIR" in message
    assert "kokoro-multi-lang-v1_1" in message
