"""Concrete local TTS providers.

The production composition can use Kokoro or the local ZipVoice clone provider.
The deterministic stub is selected by tests through environment configuration
and produces known-duration audio.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import wave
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

ZIPVOICE_MODEL_DIR_NAME = "zipvoice-distill-fp32-zh-en-emilia"
ZIPVOICE_REQUIRED_FILES = (
    "encoder.onnx",
    "decoder.onnx",
    "tokens.txt",
    "lexicon.txt",
    "lexicon-us-en.txt",
    "vocos_24khz.onnx",
)
ZIPVOICE_VOICE = "caiyu-reference"
ZIPVOICE_SAMPLE_RATE = 24000
ZIPVOICE_THREADS = 4
ZIPVOICE_SPEED = 1.0
ZIPVOICE_NUM_STEPS = 4
ZIPVOICE_ENUMERATION_PAUSE_MS = 200
ZIPVOICE_CUSTOM_LEXICON_NAME = "lexicon-sonbook-en.txt"
ZIPVOICE_REFERENCE_DIR = "voice_refs/caiyu"
ZIPVOICE_REFERENCE_AUDIO = "reference.wav"
ZIPVOICE_REFERENCE_TEXT = "reference.txt"


def split_enumeration_text(text: str) -> list[str]:
    """Split ``、`` enumerations so ZipVoice can insert an audible pause."""

    chunks = [part.strip() for part in text.split("、") if part.strip()]
    return chunks or [text]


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


class ZipVoiceTtsProvider:
    """Zero-shot voice cloning with a local reference recording."""

    def __init__(
        self,
        model_dir: Path,
        reference_audio: Path,
        reference_text: Path,
        *,
        num_threads: int = ZIPVOICE_THREADS,
        speed: float = ZIPVOICE_SPEED,
        num_steps: int = ZIPVOICE_NUM_STEPS,
    ) -> None:
        self.model_dir = Path(model_dir).expanduser()
        self.reference_audio = Path(reference_audio).expanduser()
        self.reference_text = Path(reference_text).expanduser()
        self.voice = ZIPVOICE_VOICE
        self.num_threads = int(num_threads)
        self.speed = float(speed)
        self.num_steps = int(num_steps)
        self._tts = None

        if not self.model_dir.is_dir():
            raise TtsUnavailableError(
                f"找不到本地 ZipVoice 模型目录：{self.model_dir}。"
                "请设置 SONBOOK_ZIPVOICE_MODEL_DIR。"
            )
        missing = [
            name
            for name in ZIPVOICE_REQUIRED_FILES
            if not (self.model_dir / name).is_file()
        ]
        if missing:
            raise TtsUnavailableError(
                f"本地 ZipVoice 模型目录 {self.model_dir} 缺少文件："
                f"{', '.join(missing)}。"
            )
        if not self.reference_audio.is_file():
            raise TtsUnavailableError(
                f"找不到克隆参考音频：{self.reference_audio}"
            )
        if not self.reference_text.is_file():
            raise TtsUnavailableError(
                f"找不到克隆参考文本：{self.reference_text}"
            )

        try:
            import numpy as np
            import sherpa_onnx
        except ImportError as exc:
            raise TtsUnavailableError(
                "缺少 sherpa-onnx，请先运行 "
                ".venv/bin/pip install -r requirements-dev.txt"
            ) from exc

        try:
            with wave.open(str(self.reference_audio), "rb") as reader:
                if reader.getnchannels() != 1 or reader.getsampwidth() != 2:
                    raise TtsUnavailableError(
                        "克隆参考音频必须是单声道 16-bit WAV"
                    )
                reference_sample_rate = reader.getframerate()
                reference_bytes = reader.readframes(reader.getnframes())
                reference_audio = (
                    np.frombuffer(reference_bytes, dtype=np.int16).astype(
                        np.float32
                    )
                    / 32768.0
                )
            reference_text = self.reference_text.read_text(
                encoding="utf-8"
            ).strip()
            if not reference_text:
                raise TtsUnavailableError("克隆参考文本为空")
            reference_hash = hashlib.sha256(
                reference_bytes + reference_text.encode("utf-8")
            ).hexdigest()
            custom_lexicon = Path(__file__).with_name(
                ZIPVOICE_CUSTOM_LEXICON_NAME
            )
            custom_lexicon_hash = (
                hashlib.sha256(custom_lexicon.read_bytes()).hexdigest()
                if custom_lexicon.is_file()
                else ""
            )
            self._reference_audio = reference_audio
            self._reference_sample_rate = reference_sample_rate
            self._reference_text = reference_text
            self._identity = TtsIdentity(
                engine="sherpa-onnx-zipvoice",
                model=ZIPVOICE_MODEL_DIR_NAME,
                voice=self.voice,
                params={
                    "sample_rate": ZIPVOICE_SAMPLE_RATE,
                    "speed": self.speed,
                    "num_steps": self.num_steps,
                    "enumeration_pause_ms": ZIPVOICE_ENUMERATION_PAUSE_MS,
                    "custom_lexicon_sha256": custom_lexicon_hash,
                    "reference_sha256": reference_hash,
                    "precision": "fp32",
                },
            )
            lexicon_files = [
                self.model_dir / "lexicon.txt",
                self.model_dir / "lexicon-us-en.txt",
            ]
            if custom_lexicon.is_file():
                lexicon_files.append(custom_lexicon)
            zipvoice = sherpa_onnx.OfflineTtsZipvoiceModelConfig(
                tokens=str(self.model_dir / "tokens.txt"),
                encoder=str(self.model_dir / "encoder.onnx"),
                decoder=str(self.model_dir / "decoder.onnx"),
                lexicon=",".join(str(path) for path in lexicon_files),
                vocoder=str(self.model_dir / "vocos_24khz.onnx"),
            )
            config = sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(
                    zipvoice=zipvoice,
                    num_threads=self.num_threads,
                    debug=False,
                    provider="cpu",
                )
            )
            if not config.validate():
                raise TtsUnavailableError(
                    f"本地 ZipVoice 模型配置无效：{self.model_dir}"
                )
            self._tts = sherpa_onnx.OfflineTts(config)
        except TtsUnavailableError:
            raise
        except Exception as exc:
            raise TtsUnavailableError(
                f"加载本地 ZipVoice 模型失败：{self.model_dir}：{exc}"
            ) from exc

    def identity(self) -> TtsIdentity:
        return self._identity

    def warm(self) -> None:
        if self._tts is not None:
            logger.info(
                "ZipVoice TTS model loaded: %s (reference: %s)",
                self.model_dir,
                self.reference_audio,
            )

    def synthesize(
        self, text: str, voice: str, params: dict[str, Any]
    ) -> TtsAudio:
        if self._tts is None:
            raise RuntimeError("本地 ZipVoice 模型尚未加载")
        if voice != self.voice:
            raise RuntimeError(f"不支持的音色：{voice}")
        import numpy as np

        chunks = split_enumeration_text(text)
        samples_parts: list[Any] = []
        sample_rate = 0
        for chunk in chunks:
            generated = self._tts.generate(
                text=chunk, config=self._generation_config(params)
            )
            samples = np.asarray(generated.samples, dtype=np.float32).reshape(-1)
            if samples.size == 0:
                continue
            chunk_rate = int(generated.sample_rate)
            if sample_rate and chunk_rate != sample_rate:
                raise RuntimeError("本地 ZipVoice 分块返回了不一致的采样率")
            sample_rate = chunk_rate
            samples_parts.append(samples)
        if not samples_parts:
            raise RuntimeError("本地 ZipVoice 没有返回可播放的音频")
        pause_ms = int(
            params.get("enumeration_pause_ms", ZIPVOICE_ENUMERATION_PAUSE_MS)
        )
        if len(samples_parts) > 1 and pause_ms > 0:
            pause = np.zeros(
                round(sample_rate * pause_ms / 1000), dtype=np.float32
            )
            joined: list[Any] = []
            for index, part in enumerate(samples_parts):
                if index:
                    joined.append(pause)
                joined.append(part)
            samples = np.concatenate(joined)
        else:
            samples = np.concatenate(samples_parts)
        frame_count = len(samples)
        duration_ms = round(frame_count * 1000 / sample_rate)
        return TtsAudio(
            audio=encode_wav(samples, sample_rate),
            duration_ms=duration_ms,
        )

    def _generation_config(self, params: dict[str, Any]):
        import sherpa_onnx

        generation = sherpa_onnx.GenerationConfig()
        generation.reference_audio = self._reference_audio
        generation.reference_sample_rate = self._reference_sample_rate
        generation.reference_text = self._reference_text
        generation.num_steps = int(params.get("num_steps", self.num_steps))
        generation.speed = float(params.get("speed", self.speed))
        # ZipVoice ignores min_char_in_sentence (it uses its own sentence
        # splitter), but keeping the key makes experiments explicit.
        generation.extra = {"min_char_in_sentence": "30"}
        return generation

    def close(self) -> None:
        self._tts = None


def _fail_first_texts() -> tuple[str, ...]:
    raw = os.environ.get("SONBOOK_STUB_TTS_FAIL_FIRST", "")
    return tuple(line.strip() for line in raw.splitlines() if line.strip())


def _configured_provider_kind(data_dir: Path) -> str:
    env_kind = os.environ.get("SONBOOK_TTS_PROVIDER", "").strip().lower()
    if env_kind:
        return env_kind
    config_path = data_dir / "tts.json"
    if config_path.is_file():
        try:
            configured = json.loads(
                config_path.read_text(encoding="utf-8")
            ).get("provider", "")
            if configured:
                return str(configured).strip().lower()
        except (OSError, ValueError, AttributeError):
            logger.warning("无法读取 TTS 配置：%s，回退到 kokoro", config_path)
    return "kokoro"


def create_tts_provider(
    data_dir: Path, *, num_threads: int | None = None
) -> StubTtsProvider | KokoroTtsProvider | ZipVoiceTtsProvider:
    data_dir = Path(data_dir)
    kind = _configured_provider_kind(data_dir)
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
    if kind == "zipvoice":
        model_dir = Path(
            os.environ.get(
                "SONBOOK_ZIPVOICE_MODEL_DIR",
                data_dir / "models" / ZIPVOICE_MODEL_DIR_NAME,
            )
        ).expanduser()
        reference_dir = data_dir / ZIPVOICE_REFERENCE_DIR
        reference_audio = Path(
            os.environ.get(
                "SONBOOK_ZIPVOICE_REFERENCE_AUDIO",
                reference_dir / ZIPVOICE_REFERENCE_AUDIO,
            )
        ).expanduser()
        reference_text = Path(
            os.environ.get(
                "SONBOOK_ZIPVOICE_REFERENCE_TEXT",
                reference_dir / ZIPVOICE_REFERENCE_TEXT,
            )
        ).expanduser()
        return ZipVoiceTtsProvider(
            model_dir,
            reference_audio,
            reference_text,
            num_threads=ZIPVOICE_THREADS if num_threads is None else num_threads,
        )
    raise TtsUnavailableError(
        f"未知的 TTS provider：{kind}（支持 kokoro、zipvoice 和测试用 stub）"
    )
