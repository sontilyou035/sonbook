import json
import subprocess
import tempfile

import httpx
import pytest


@pytest.fixture(autouse=True)
def _no_background_generation(monkeypatch):
    # These tests assert exactly which foreground request synthesized what;
    # ticket 08's background queue is exercised in test_generation.py.
    monkeypatch.setenv("SONBOOK_BACKGROUND_GENERATION", "off")


def _sentence(chapter: dict, text: str) -> dict:
    for paragraph in chapter["paragraphs"]:
        for sentence in paragraph["sentences"]:
            if sentence["text"] == text:
                return sentence
    raise AssertionError(f"没有找到句子：{text}")


def _playback(
    client: httpx.Client,
    book_id: str,
    ordinal: int,
    *,
    chapter: int = 0,
    max_ms: int | None = None,
    offset_ms: int | None = None,
):
    params: dict[str, object] = {"from": ordinal}
    if max_ms is not None:
        params["maxMs"] = max_ms
    if offset_ms is not None:
        params["offsetMs"] = offset_ms
    return client.get(
        f"/api/books/{book_id}/chapters/{chapter}/playback",
        params=params,
    )


def _probe_audio(data: bytes) -> dict:
    """Ask ffmpeg's probe tools what the delivered audio actually is."""

    with tempfile.NamedTemporaryFile(suffix=".m4a") as handle:
        handle.write(data)
        handle.flush()
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_name,sample_rate,channels",
                "-of",
                "json",
                handle.name,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    payload = json.loads(result.stdout)
    stream = payload["streams"][0]
    return {
        "duration_ms": round(float(payload["format"]["duration"]) * 1000),
        "codec": stream["codec_name"],
        "sample_rate": int(stream["sample_rate"]),
        "channels": int(stream["channels"]),
    }


def _ready_book(client, upload, wait_for_import, filename="first-book.epub"):
    response = upload(client, filename)
    assert response.status_code == 201, response.text
    book = wait_for_import(client, response.json()["id"])
    assert book["status"] == "ready", book
    chapter = client.get(f"/api/books/{book['id']}/chapters/0").json()
    return book, chapter


def _audio_fetch(client: httpx.Client, body: dict) -> httpx.Response:
    response = client.get(body["audioUrl"])
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("audio/mp4")
    return response


def test_clicking_a_sentence_returns_a_small_compressed_first_block(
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
    assert body["mediaType"] == "audio/mp4"
    assert body["durationMs"] == 1000
    assert body["timeline"] == [
        {
            "sentenceOrdinal": sentence["ordinal"],
            "startMs": 0,
            "endMs": 1000,
        }
    ]
    assert body["next"] == {"sentenceOrdinal": sentence["ordinal"] + 1, "offsetMs": 0}
    assert body["chapterEnd"] is False
    assert body["nextChapterOrdinal"] == 1

    audio = _audio_fetch(client, body)
    assert not audio.content.startswith(b"RIFF")
    assert len(audio.content) < 20000  # compressed, not a 48 kB PCM WAV second
    assert _probe_audio(audio.content) == {
        "duration_ms": 1000,
        "codec": "aac",
        "sample_rate": 24000,
        "channels": 1,
    }

    events = tts_calls(server.data_dir)
    assert [event["event"] for event in events] == ["warm", "synthesize"]
    assert events[1]["text"] == sentence["text"]
    assert events[1]["voice"] == "stub-voice"
    assert events[1]["ok"] is True


def test_the_first_block_is_small_when_starting_inside_the_chapter(
    client, upload, wait_for_import
):
    book, chapter = _ready_book(client, upload, wait_for_import)
    sentence = _sentence(chapter, "这是第二句！")

    body = _playback(client, book["id"], sentence["ordinal"]).json()
    assert body["timeline"] == [
        {"sentenceOrdinal": sentence["ordinal"], "startMs": 0, "endMs": 1000}
    ]
    assert body["next"] == {"sentenceOrdinal": sentence["ordinal"] + 1, "offsetMs": 0}
    assert body["chapterEnd"] is False


def test_max_ms_packs_consecutive_sentences_into_one_accurate_block(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(client, upload, wait_for_import)
    sentences = [
        sentence
        for paragraph in chapter["paragraphs"]
        for sentence in paragraph["sentences"]
    ]

    response = _playback(client, book["id"], 0, max_ms=3300)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["timeline"] == [
        {"sentenceOrdinal": sentences[0]["ordinal"], "startMs": 0, "endMs": 1000},
        {"sentenceOrdinal": sentences[1]["ordinal"], "startMs": 1150, "endMs": 2150},
        {"sentenceOrdinal": sentences[2]["ordinal"], "startMs": 2300, "endMs": 3300},
    ]
    assert body["durationMs"] == 3300
    assert body["next"] == {"sentenceOrdinal": sentences[3]["ordinal"], "offsetMs": 0}
    assert body["chapterEnd"] is False
    assert body["nextChapterOrdinal"] == 1

    audio = _audio_fetch(client, body)
    assert not audio.content.startswith(b"RIFF")
    assert _probe_audio(audio.content) == {
        "duration_ms": 3300,
        "codec": "aac",
        "sample_rate": 24000,
        "channels": 1,
    }

    synthesized = [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ]
    assert synthesized == ["这是第一句。", "这是第二句！", "他说：今天很好。"]

    again = _playback(client, book["id"], 0, max_ms=3300)
    assert again.status_code == 200, again.text
    assert again.json()["audioUrl"] == body["audioUrl"]
    assert client.get(again.json()["audioUrl"]).content == audio.content
    assert [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ] == synthesized


def test_sentence_gap_is_in_the_assembled_audio_and_the_timeline(
    client, upload, wait_for_import
):
    book, chapter = _ready_book(
        client, upload, wait_for_import, filename="toc-grouped.epub"
    )
    sentences = [
        sentence
        for paragraph in chapter["paragraphs"]
        for sentence in paragraph["sentences"]
    ]
    assert len(sentences) == 4

    response = _playback(client, book["id"], 0, max_ms=60000)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["timeline"] == [
        {"sentenceOrdinal": 0, "startMs": 0, "endMs": 1000},
        {"sentenceOrdinal": 1, "startMs": 1150, "endMs": 2150},
        {"sentenceOrdinal": 2, "startMs": 2300, "endMs": 3300},
        {"sentenceOrdinal": 3, "startMs": 3450, "endMs": 4450},
    ]
    assert body["durationMs"] == 4450
    assert body["next"] is None
    assert body["chapterEnd"] is True

    audio = _audio_fetch(client, body)
    assert _probe_audio(audio.content) == {
        "duration_ms": 4450,
        "codec": "aac",
        "sample_rate": 24000,
        "channels": 1,
    }


def test_a_long_sentence_is_split_at_a_comma_and_keeps_one_sentence_timeline(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(
        client, upload, wait_for_import, filename="long-sentence.epub"
    )
    first_sentence = chapter["paragraphs"][0]["sentences"][0]
    assert first_sentence["text"] == (
        "在很久很久以前，有一个很长很长的故事从这里开始，并且一直讲到了今天还没有结束。"
    )

    first = _playback(client, book["id"], first_sentence["ordinal"])
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["timeline"] == [
        {"sentenceOrdinal": first_sentence["ordinal"], "startMs": 0, "endMs": 1000}
    ]
    assert first_body["next"] == {
        "sentenceOrdinal": first_sentence["ordinal"],
        "offsetMs": 1000,
    }
    assert first_body["chapterEnd"] is False
    assert first_body["durationMs"] == 1000
    assert _probe_audio(_audio_fetch(client, first_body).content)["duration_ms"] == 1000
    assert [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ] == ["在很久很久以前，"]

    continuation = _playback(client, book["id"], 0, max_ms=60000)
    assert continuation.status_code == 200, continuation.text
    body = continuation.json()
    later_long_sentence = chapter["paragraphs"][2]["sentences"][0]["text"]
    assert later_long_sentence == "这是一个出现在后面的非常非常长的句子，它真的不应该在播放块里被切开。"
    assert body["timeline"] == [
        {"sentenceOrdinal": first_sentence["ordinal"], "startMs": 0, "endMs": 1000},
        {"sentenceOrdinal": first_sentence["ordinal"], "startMs": 1150, "endMs": 2150},
        {"sentenceOrdinal": 1, "startMs": 2300, "endMs": 3300},
        {"sentenceOrdinal": 2, "startMs": 3450, "endMs": 4450},
    ]
    assert body["durationMs"] == 4450
    assert body["next"] is None
    assert body["chapterEnd"] is True
    assert body["nextChapterOrdinal"] == 1
    assert _probe_audio(_audio_fetch(client, body).content)["duration_ms"] == 4450

    synthesized = [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ]
    assert synthesized == [
        "在很久很久以前，",
        "有一个很长很长的故事从这里开始，并且一直讲到了今天还没有结束。",
        "下一句很短。",
        later_long_sentence,
    ]
    assert synthesized.count("在很久很久以前，") == 1
    assert synthesized.count(later_long_sentence) == 1


def test_first_block_does_not_synthesize_the_long_sentence_remainder(
    server_factory, upload, wait_for_import, tts_calls
):
    remainder = "有一个很长很长的故事从这里开始，并且一直讲到了今天还没有结束。"
    server = server_factory(env={"SONBOOK_STUB_TTS_FAIL_FIRST": remainder})
    with httpx.Client(base_url=server.base_url, timeout=15.0) as client:
        book, chapter = _ready_book(
            client, upload, wait_for_import, filename="long-sentence.epub"
        )
        first = _playback(client, book["id"], 0)
        assert first.status_code == 200, first.text
        assert first.json()["durationMs"] == 1000
        synthesized = [
            event["text"]
            for event in tts_calls(server.data_dir)
            if event["event"] == "synthesize"
        ]
        assert synthesized == ["在很久很久以前，"]
        assert remainder not in synthesized

        continuation = _playback(client, book["id"], 0, max_ms=60000)
        assert continuation.status_code == 500
        assert "朗读失败" in continuation.json()["detail"]


def test_only_the_chapter_first_sentence_is_split_at_a_comma(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(
        client, upload, wait_for_import, filename="long-sentence.epub"
    )
    later_sentence = chapter["paragraphs"][2]["sentences"][0]
    assert len(later_sentence["text"]) > 32
    assert "，" in later_sentence["text"]

    body = _playback(client, book["id"], later_sentence["ordinal"]).json()
    assert body["timeline"] == [
        {
            "sentenceOrdinal": later_sentence["ordinal"],
            "startMs": 0,
            "endMs": 1000,
        }
    ]
    assert body["next"] is None
    assert body["chapterEnd"] is True
    assert body["nextChapterOrdinal"] == 1

    synthesized = [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ]
    assert synthesized == [later_sentence["text"]]


def test_cursor_offset_continues_a_split_sentence_from_the_suffix(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(
        client, upload, wait_for_import, filename="long-sentence.epub"
    )
    first = _playback(client, book["id"], 0).json()
    assert first["next"] == {"sentenceOrdinal": 0, "offsetMs": 1000}

    cursor = first["next"]
    small = _playback(
        client,
        book["id"],
        cursor["sentenceOrdinal"],
        offset_ms=cursor["offsetMs"],
    )
    assert small.status_code == 200, small.text
    body = small.json()
    assert body["timeline"] == [
        {"sentenceOrdinal": 0, "startMs": 0, "endMs": 1000}
    ]
    assert body["next"] == {"sentenceOrdinal": 1, "offsetMs": 0}
    assert body["chapterEnd"] is False
    assert _probe_audio(_audio_fetch(client, body).content)["duration_ms"] == 1000

    block = _playback(
        client,
        book["id"],
        cursor["sentenceOrdinal"],
        max_ms=60000,
        offset_ms=cursor["offsetMs"],
    ).json()
    assert block["timeline"] == [
        {"sentenceOrdinal": 0, "startMs": 0, "endMs": 1000},
        {"sentenceOrdinal": 1, "startMs": 1150, "endMs": 2150},
        {"sentenceOrdinal": 2, "startMs": 2300, "endMs": 3300},
    ]
    assert block["chapterEnd"] is True
    assert block["next"] is None

    beyond = _playback(client, book["id"], 0, offset_ms=2000)
    assert beyond.status_code == 400
    assert "超出" in beyond.json()["detail"]

    synthesized = [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ]
    assert synthesized.count("在很久很久以前，") == 1


def test_chapter_end_and_next_chapter_ordinal(
    client, upload, wait_for_import
):
    book, chapter = _ready_book(client, upload, wait_for_import)
    sentences = [
        sentence
        for paragraph in chapter["paragraphs"]
        for sentence in paragraph["sentences"]
    ]

    last = _playback(client, book["id"], sentences[-1]["ordinal"]).json()
    assert last["timeline"] == [
        {
            "sentenceOrdinal": sentences[-1]["ordinal"],
            "startMs": 0,
            "endMs": 1000,
        }
    ]
    assert last["next"] is None
    assert last["chapterEnd"] is True
    assert last["nextChapterOrdinal"] == 1

    tail = _playback(
        client,
        book["id"],
        sentences[-2]["ordinal"],
        max_ms=60000,
    ).json()
    assert [entry["sentenceOrdinal"] for entry in tail["timeline"]] == [
        sentences[-2]["ordinal"],
        sentences[-1]["ordinal"],
    ]
    assert tail["next"] is None
    assert tail["chapterEnd"] is True
    assert tail["nextChapterOrdinal"] == 1

    final_chapter = client.get(f"/api/books/{book['id']}/chapters/1").json()
    final_sentence = final_chapter["paragraphs"][0]["sentences"][-1]
    end = _playback(
        client, book["id"], final_sentence["ordinal"], chapter=1, max_ms=60000
    ).json()
    assert end["next"] is None
    assert end["chapterEnd"] is True
    assert end["nextChapterOrdinal"] is None


def test_footnote_markers_stay_in_the_text_but_are_not_sent_to_tts(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(
        client, upload, wait_for_import, filename="illustrated.epub"
    )
    sentence = _sentence(chapter, "带脚注的句子[1]后续文字。")
    assert "[1]" in sentence["text"]

    response = _playback(client, book["id"], sentence["ordinal"])
    assert response.status_code == 200, response.text
    assert response.json()["timeline"][0]["sentenceOrdinal"] == sentence["ordinal"]

    synthesized = [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ]
    assert synthesized == ["带脚注的句子后续文字。"]
    assert all("[1]" not in text and "［1］" not in text for text in synthesized)

    visible = client.get(f"/api/books/{book['id']}/chapters/0").json()
    assert _sentence(visible, "带脚注的句子[1]后续文字。")["id"] == sentence["id"]


def test_bare_superscript_footnote_numbers_are_shown_but_not_synthesized(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(
        client, upload, wait_for_import, filename="footnote-sup.epub"
    )
    sentence = _sentence(chapter, "裸上标[2]之后的文字。")

    response = _playback(client, book["id"], sentence["ordinal"])
    assert response.status_code == 200, response.text

    synthesized = [
        event["text"]
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize"
    ]
    assert synthesized == ["裸上标之后的文字。"]
    assert all("2" not in text for text in synthesized)


def test_punctuation_only_sentence_plays_a_short_silence(
    client, upload, wait_for_import, server, tts_calls
):
    book, chapter = _ready_book(
        client, upload, wait_for_import, filename="speech-edges.epub"
    )
    dash = _sentence(chapter, "——")

    response = _playback(client, book["id"], dash["ordinal"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["timeline"] == [
        {"sentenceOrdinal": dash["ordinal"], "startMs": 0, "endMs": 250}
    ]
    assert _probe_audio(_audio_fetch(client, body).content) == {
        "duration_ms": 250,
        "codec": "aac",
        "sample_rate": 24000,
        "channels": 1,
    }

    assert not any(
        event["event"] == "synthesize"
        and event["text"] in {"", "——", "……"}
        for event in tts_calls(server.data_dir)
    )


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
        before_block = _playback(client, book["id"], 0, max_ms=3000)
        assert before_block.status_code == 200, before_block.text
        block_before = client.get(before_block.json()["audioUrl"]).content
    first.stop()

    second = server_factory(data_dir)
    with httpx.Client(base_url=second.base_url, timeout=15.0) as client:
        after = _playback(client, book["id"], sentence["ordinal"])
        assert after.status_code == 200, after.text
        assert after.json()["audioUrl"] == before.json()["audioUrl"]
        assert client.get(after.json()["audioUrl"]).content == audio_before
        after_block = _playback(client, book["id"], 0, max_ms=3000)
        assert after_block.status_code == 200, after_block.text
        assert after_block.json()["audioUrl"] == before_block.json()["audioUrl"]
        assert (
            client.get(after_block.json()["audioUrl"]).content == block_before
        )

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
        audio = _audio_fetch(client, retry.json())
        assert _probe_audio(audio.content)["duration_ms"] == 1000

    attempts = [
        event
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize" and event["text"] == sentence["text"]
    ]
    assert [event["ok"] for event in attempts] == [False, True]


def test_a_block_that_cannot_synthesize_one_sentence_returns_an_error_and_retry_works(
    server_factory, upload, wait_for_import, tts_calls
):
    server = server_factory(env={"SONBOOK_STUB_TTS_FAIL_FIRST": "然后离开了。"})
    with httpx.Client(base_url=server.base_url, timeout=15.0) as client:
        book, chapter = _ready_book(client, upload, wait_for_import)
        target = _sentence(chapter, "这是第二句！")

        failed = _playback(client, book["id"], target["ordinal"], max_ms=60000)
        assert failed.status_code == 500
        assert "朗读失败" in failed.json()["detail"]

        retried = _playback(client, book["id"], target["ordinal"], max_ms=60000)
        assert retried.status_code == 200, retried.text
        body = retried.json()
        assert body["timeline"][0]["sentenceOrdinal"] == target["ordinal"]
        assert any(entry["sentenceOrdinal"] == 3 for entry in body["timeline"])

    attempts = [
        event
        for event in tts_calls(server.data_dir)
        if event["event"] == "synthesize" and event["text"] == "然后离开了。"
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
    assert client.get("/api/blocks/" + "0" * 64).status_code == 404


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
