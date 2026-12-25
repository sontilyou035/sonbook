"""Concrete local TTS providers.

The production composition uses Kokoro. The deterministic stub is selected by
tests through environment configuration and produces known-duration audio.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from .audio import encode_wav, silent_wav
from .tts import TtsAudio, TtsIdentity, TtsUnavailableError

logger = logging.getLogger("sonbook.tts")

STUB_TTS_LOG = "stub-tts-calls.jsonl"
STUB_VOICE = "stub-voice"
STUB_ENGINE = "stub"
STUB_MODEL = "deterministic"

KOKORO_MODEL_DIR_NAME = "kokoro-multi-lang-v1_1"
KOKORO_REQUIRED_FILES = (
    "model.onnx",
    "voices.bin",
    "tokens.txt",
    "lexicon-us-en.txt",
    "lexicon-zh.txt",
    "date-zh.fst",
    "number-zh.fst",
    "phone-zh.fst",
)
KOKORO_VOICE = "zf_001"
KOKORO_SID = 3
KOKORO_THREADS = 4
KOKORO_BACKGROUND_THREADS = 2
KOKORO_SAMPLE_RATE = 24000
KOKORO_PRONUNCIATION_OVERRIDES = (
    Path(__file__).with_name("tts_pronunciation_zh.txt")
)


class StubTtsProvider:
    """Deterministic silence with a known duration for automated tests."""

    def __init__(
        self,
        log_path: Path,
        duration_ms: int = 1000,
        sample_rate: int = KOKORO_SAMPLE_RATE,
        fail_first_texts: tuple[str, ...] = (),
        fail_times: int = 1,
        delay_ms: int = 0,
    ) -> None:
        self.log_path = Path(log_path)
        self.duration_ms = int(duration_ms)
        self.sample_rate = int(sample_rate)
        self._fail_remaining = {
            text: max(1, int(fail_times)) for text in fail_first_texts
        }
        self.delay_ms = int(delay_ms)
        self._lock = threading.Lock()
        self._identity = TtsIdentity(
            engine=STUB_ENGINE,
            model=STUB_MODEL,
            voice=STUB_VOICE,
            params={
                "sample_rate": self.sample_rate,
                "duration_ms": self.duration_ms,
            },
        )

    def identity(self) -> TtsIdentity:
        return self._identity

    def _log(self, event: dict[str, Any]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(
            {"at": round(time.time(), 3), **event}, ensure_ascii=False
        )
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()

    def warm(self) -> None:
        self._log(
            {
                "event": "warm",
                "engine": self._identity.engine,
                "model": self._identity.model,
                "voice": self._identity.voice,
            }
        )

    def synthesize(
        self, text: str, voice: str, params: dict[str, Any]
    ) -> TtsAudio:
        fail = False
        with self._lock:
            remaining = self._fail_remaining.get(text, 0)
            if remaining > 0:
                self._fail_remaining[text] = remaining - 1
                fail = True
        self._log(
            {
                "event": "synthesize",
                "engine": self._identity.engine,
                "model": self._identity.model,
                "voice": voice,
                "text": text,
                "ok": not fail,
            }
        )
        if fail:
            raise RuntimeError("stub 合成失败")
        if self.delay_ms > 0:
            time.sleep(self.delay_ms / 1000)
        duration_ms = int(params.get("duration_ms", self.duration_ms))
        sample_rate = int(params.get("sample_rate", self.sample_rate))
        return TtsAudio(
            audio=silent_wav(duration_ms, sample_rate),
            duration_ms=duration_ms,
        )

    def close(self) -> None:
        return None


class KokoroTtsProvider:
    """The production provider: sherpa-onnx Kokoro v1.1-zh, zf_001, 4 threads."""

    def __init__(
        self,
        model_dir: Path,
        *,
        voice: str = KOKORO_VOICE,
        sid: int = KOKORO_SID,
        num_threads: int = KOKORO_THREADS,
    ) -> None:
        self.model_dir = Path(model_dir).expanduser()
        self.voice = voice
        self.sid = sid
        self.num_threads = num_threads
        self._tts = None

        if not self.model_dir.is_dir():
            raise TtsUnavailableError(
                f"找不到本地 TTS 模型目录：{self.model_dir}。"
                "请设置 SONBOOK_TTS_MODEL_DIR 指向 kokoro-multi-lang-v1_1 目录，"
                "或把模型放到数据目录的 models/kokoro-multi-lang-v1_1。"
            )
        missing = [
            name
            for name in KOKORO_REQUIRED_FILES
            if not (self.model_dir / name).is_file()
        ]
        if missing:
            raise TtsUnavailableError(
                f"本地 TTS 模型目录 {self.model_dir} 缺少文件：{', '.join(missing)}。"
                "请重新取得完整的 kokoro-multi-lang-v1_1 模型。"
            )
        try:
            import sherpa_onnx
        except ImportError as exc:
            raise TtsUnavailableError(
                "缺少 sherpa-onnx，请先运行 .venv/bin/pip install -r requirements-dev.txt"
            ) from exc

        self._identity = TtsIdentity(
            engine="sherpa-onnx",
            model=KOKORO_MODEL_DIR_NAME,
            voice=voice,
            params={
                "sid": sid,
                "sample_rate": KOKORO_SAMPLE_RATE,
                "rule_fsts": ["date-zh", "number-zh", "phone-zh"],
            },
        )
        model_dir = self.model_dir
        if not KOKORO_PRONUNCIATION_OVERRIDES.is_file():
            raise TtsUnavailableError(
                f"找不到发音覆盖词典：{KOKORO_PRONUNCIATION_OVERRIDES}"
            )
        try:
            kokoro = sherpa_onnx.OfflineTtsKokoroModelConfig(
                model=str(model_dir / "model.onnx"),
                voices=str(model_dir / "voices.bin"),
                tokens=str(model_dir / "tokens.txt"),
                lexicon=",".join(
                    [
                        str(model_dir / "lexicon-us-en.txt"),
                        str(model_dir / "lexicon-zh.txt"),
                        str(KOKORO_PRONUNCIATION_OVERRIDES),
                    ]
                ),
            )
            config = sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(
                    kokoro=kokoro,
                    num_threads=num_threads,
                    debug=False,
                    provider="cpu",
                ),
                rule_fsts=",".join(
                    str(model_dir / name)
                    for name in ("date-zh.fst", "number-zh.fst", "phone-zh.fst")
                ),
            )
            if not config.validate():
                raise TtsUnavailableError(
                    f"本地 TTS 模型配置无效：{self.model_dir}"
                )
            self._tts = sherpa_onnx.OfflineTts(config)
        except TtsUnavailableError:
            raise
        except Exception as exc:
            raise TtsUnavailableError(
                f"加载本地 TTS 模型失败：{self.model_dir}：{exc}"
            ) from exc

    def identity(self) -> TtsIdentity:
        return self._identity

    def warm(self) -> None:
        if self._tts is None:
            return
        try:
            self._tts.generate(text="预热。", sid=self.sid, speed=1.0)
        except Exception as exc:
            raise TtsUnavailableError(
                f"本地 TTS 模型预热失败：{self.model_dir}：{exc}"
            ) from exc
        logger.info("Kokoro TTS model loaded and warmed: %s", self.model_dir)

    def synthesize(
        self, text: str, voice: str, params: dict[str, Any]
    ) -> TtsAudio:
        if self._tts is None:
            raise RuntimeError("本地 TTS 模型尚未加载")
        if voice != self.voice:
            raise RuntimeError(f"不支持的音色：{voice}")
        generated = self._tts.generate(
            text=text, sid=int(params.get("sid", self.sid)), speed=1.0
        )
        samples = generated.samples
        sample_rate = int(generated.sample_rate)
        frame_count = len(samples)
        duration_ms = round(frame_count * 1000 / sample_rate)
        return TtsAudio(
            audio=encode_wav(samples, sample_rate),
            duration_ms=duration_ms,
        )

    def close(self) -> None:
        self._tts = None


def _fail_first_texts() -> tuple[str, ...]:
    raw = os.environ.get("SONBOOK_STUB_TTS_FAIL_FIRST", "")
    return tuple(line.strip() for line in raw.splitlines() if line.strip())


def create_tts_provider(
    data_dir: Path, *, num_threads: int | None = None
) -> StubTtsProvider | KokoroTtsProvider:
    data_dir = Path(data_dir)
    kind = os.environ.get("SONBOOK_TTS_PROVIDER", "kokoro").strip().lower()
    if kind == "stub":
        log_path = Path(
            os.environ.get("SONBOOK_STUB_TTS_LOG", data_dir / STUB_TTS_LOG)
        )
        duration_ms = int(os.environ.get("SONBOOK_STUB_TTS_DURATION_MS", "1000"))
        delay_ms = int(os.environ.get("SONBOOK_STUB_TTS_DELAY_MS", "0"))
        fail_times = int(os.environ.get("SONBOOK_STUB_TTS_FAIL_TIMES", "1"))
        return StubTtsProvider(
            log_path=log_path,
            duration_ms=duration_ms,
            fail_first_texts=_fail_first_texts(),
            fail_times=fail_times,
            delay_ms=delay_ms,
        )
    if kind == "kokoro":
        model_dir = Path(
            os.environ.get(
                "SONBOOK_TTS_MODEL_DIR",
                data_dir / "models" / KOKORO_MODEL_DIR_NAME,
            )
        ).expanduser()
        return KokoroTtsProvider(
            model_dir,
            num_threads=KOKORO_THREADS if num_threads is None else num_threads,
        )
    raise TtsUnavailableError(
        f"未知的 TTS provider：{kind}（支持 kokoro 和测试用 stub）"
    )
