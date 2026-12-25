#!/usr/bin/env python3
"""Generate voice-comparison samples for the standard Chinese test passage.

This is an experiment script, not part of the app runtime.
"""
from __future__ import annotations

import math
import sys
import time
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from sonbook.tts import normalize_text  # noqa: E402
from sonbook.sentences import split_sentences  # noqa: E402

MODEL_DIR = REPO / "bench/models/kokoro-multi-lang-v1_1"
ZIP_DIR = REPO / "bench/models/zipvoice/sherpa-onnx-zipvoice-distill-int8-zh-en-emilia"
VOCOS = REPO / "bench/models/zipvoice/vocos_24khz.onnx"
LEXICON_EN = REPO / "bench/models/zipvoice/lexicon-en-us.txt"
REF_AUDIO = REPO / "bench/samples/kokoro_v1_1_sid3_zf_001.wav"
REF_TEXT_FILE = REPO / "bench/text/sample.txt"
TEXT_FILE = REPO / "docs/voice-standard-zh.txt"
PRONUNCIATION_OVERRIDES = REPO / "src/sonbook/tts_pronunciation_zh.txt"
OUT = REPO / "bench/samples/voice-standard"
PAUSE_MS = 150


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as f:
        assert f.getsampwidth() == 2
        assert f.getnchannels() == 1
        sr = f.getframerate()
        pcm = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)
    return (pcm.astype(np.float32) / 32768.0), sr


def write_wav(path: Path, samples: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sr)
        f.writeframes(pcm.tobytes())


def silence(ms: int, sr: int) -> np.ndarray:
    return np.zeros(int(sr * ms / 1000), dtype=np.float32)


def load_kokoro(sid: int = 3, threads: int = 4):
    kokoro = sherpa_onnx.OfflineTtsKokoroModelConfig(
        model=str(MODEL_DIR / "model.onnx"),
        voices=str(MODEL_DIR / "voices.bin"),
        tokens=str(MODEL_DIR / "tokens.txt"),
        lexicon=",".join(
            [
                str(MODEL_DIR / "lexicon-us-en.txt"),
                str(MODEL_DIR / "lexicon-zh.txt"),
                str(PRONUNCIATION_OVERRIDES),
            ]
        ),
    )
    config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            kokoro=kokoro, num_threads=threads, debug=False, provider="cpu"
        ),
        rule_fsts=",".join(str(MODEL_DIR / f) for f in ("date-zh.fst", "number-zh.fst", "phone-zh.fst")),
    )
    return sherpa_onnx.OfflineTts(config), sid


def kokoro_generate(tts, text: str, sid: int, extra: dict[str, str] | None = None):
    if not extra:
        return tts.generate(text=text, sid=sid, speed=1.0)
    gen = sherpa_onnx.GenerationConfig()
    gen.sid = sid
    gen.speed = 1.0
    gen.extra = dict(extra)
    return tts.generate(text=text, config=gen)


def load_zipvoice(threads: int = 4):
    zipvoice = sherpa_onnx.OfflineTtsZipvoiceModelConfig(
        tokens=str(ZIP_DIR / "tokens.txt"),
        encoder=str(ZIP_DIR / "encoder.int8.onnx"),
        decoder=str(ZIP_DIR / "decoder.int8.onnx"),
        lexicon=",".join([str(ZIP_DIR / "lexicon.txt"), str(LEXICON_EN)]),
        vocoder=str(VOCOS),
    )
    config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            zipvoice=zipvoice, num_threads=threads, debug=False, provider="cpu"
        )
    )
    assert config.validate()
    return sherpa_onnx.OfflineTts(config)


def paragraphs() -> list[str]:
    return [p.strip() for p in TEXT_FILE.read_text(encoding="utf-8").split("\n\n") if p.strip()]


def kokoro_sentencewise(
    tts,
    sid: int,
    pause_ms: int,
    label: str,
    extra: dict[str, str] | None = None,
) -> None:
    parts: list[np.ndarray] = []
    sr = 24000
    first = True
    for paragraph in paragraphs():
        for start, end in split_sentences(paragraph):
            text = normalize_text(paragraph[start:end])
            generated = kokoro_generate(tts, text, sid, extra)
            if not first and pause_ms:
                parts.append(silence(pause_ms, generated.sample_rate))
            first = False
            parts.append(np.asarray(generated.samples, dtype=np.float32))
            sr = generated.sample_rate
        if pause_ms:
            parts.append(silence(pause_ms, sr))
    out = np.concatenate(parts)
    write_wav(OUT / f"{label}.wav", out, sr)
    print(f"{label}: {len(out) / sr:.1f}s")


def kokoro_paragraphwise(
    tts,
    sid: int,
    label: str,
    extra: dict[str, str] | None = None,
) -> None:
    parts: list[np.ndarray] = []
    sr = 24000
    for index, paragraph in enumerate(paragraphs()):
        if index:
            parts.append(silence(300, sr))
        generated = kokoro_generate(tts, normalize_text(paragraph), sid, extra)
        sr = generated.sample_rate
        parts.append(np.asarray(generated.samples, dtype=np.float32))
    out = np.concatenate(parts)
    write_wav(OUT / f"{label}.wav", out, sr)
    print(f"{label}: {len(out) / sr:.1f}s")


def zipvoice_sample() -> None:
    tts = load_zipvoice()
    ref, ref_sr = read_wav(REF_AUDIO)
    ref_text = REF_TEXT_FILE.read_text(encoding="utf-8").strip()
    gen = sherpa_onnx.GenerationConfig()
    gen.reference_audio = ref
    gen.reference_sample_rate = ref_sr
    gen.reference_text = ref_text
    gen.num_steps = 4
    # The Python binding returns a copy from .extra, so item assignment is
    # silently lost; assign a fresh dict.
    gen.extra = {"min_char_in_sentence": "30"}
    parts: list[np.ndarray] = []
    sr = 24000
    for index, paragraph in enumerate(paragraphs()):
        t0 = time.monotonic()
        audio = tts.generate(normalize_text(paragraph), gen)
        wall = time.monotonic() - t0
        if len(audio.samples) == 0:
            print("zipvoice failed on paragraph", index)
            return
        sr = audio.sample_rate
        duration = len(audio.samples) / sr
        print(f"zipvoice para {index}: {wall:.2f}s / {duration:.2f}s = RTF {wall / duration:.2f}")
        if index:
            parts.append(silence(300, sr))
        parts.append(np.asarray(audio.samples, dtype=np.float32))
    out = np.concatenate(parts)
    write_wav(OUT / "zipvoice_paragraphs.wav", out, sr)
    print(f"zipvoice_paragraphs: {len(out) / sr:.1f}s")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "kokoro"):
        tts, sid = load_kokoro(3)
        kokoro_sentencewise(tts, sid, PAUSE_MS, "kokoro_zf001_sentence_150ms")
        kokoro_sentencewise(tts, sid, 0, "kokoro_zf001_sentence_nopause")
        kokoro_paragraphwise(tts, sid, "kokoro_zf001_paragraph")
    if which in ("all", "variants"):
        tts, sid = load_kokoro(3)
        kokoro_sentencewise(
            tts,
            sid,
            PAUSE_MS,
            "kokoro_zf001_sentence_coherent",
            {"min_words_in_sentence": "1000", "max_words_in_sentence": "1000"},
        )
        kokoro_sentencewise(
            tts,
            sid,
            PAUSE_MS,
            "kokoro_zf001_sentence_balanced",
            {"min_words_in_sentence": "20", "max_words_in_sentence": "200"},
        )
        kokoro_paragraphwise(
            tts,
            sid,
            "kokoro_zf001_paragraph_coherent",
            {"min_words_in_sentence": "1000", "max_words_in_sentence": "1000"},
        )
    if which in ("all", "zipvoice"):
        zipvoice_sample()


if __name__ == "__main__":
    main()
