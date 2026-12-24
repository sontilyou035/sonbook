"""Local text-to-speech provider seam, text normalization, and segment cache.

The provider is the only part that knows about a concrete engine. The service
above it turns a sentence into a cached, playable audio segment and keeps the
model loaded across requests.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger("sonbook.tts")

CACHE_KEY_PATTERN = re.compile(r"[0-9a-f]{64}")


class SynthesisError(Exception):
    """A sentence could not be synthesized; the message is safe to show."""


class TtsUnavailableError(RuntimeError):
    """The configured local TTS provider cannot be started."""


@dataclass(frozen=True)
class TtsAudio:
    audio: bytes
    duration_ms: int
    media_type: str = "audio/wav"


@dataclass(frozen=True)
class TtsIdentity:
    engine: str
    model: str
    voice: str
    params: dict[str, Any] = field(default_factory=dict)


class TtsProvider(Protocol):
    def identity(self) -> TtsIdentity: ...

    def warm(self) -> None: ...

    def synthesize(
        self, text: str, voice: str, params: dict[str, Any]
    ) -> TtsAudio: ...

    def close(self) -> None: ...


_WHITESPACE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Text that goes into both the cache key and the local TTS engine."""

    return _WHITESPACE.sub(" ", text).strip()


def segment_cache_key(identity: TtsIdentity, normalized_text: str) -> str:
    payload = {
        "engine": identity.engine,
        "model": identity.model,
        "voice": identity.voice,
        "params": identity.params,
        "text": normalized_text,
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


_MEDIA_EXTENSIONS = {
    "audio/wav": ".wav",
    "audio/aac": ".aac",
    "audio/mp4": ".m4a",
}


@dataclass(frozen=True)
class SegmentAudio:
    cache_key: str
    path: Path
    media_type: str
    duration_ms: int


class TtsService:
    """Synthesizes sentences once, persists the audio, and reuses it."""

    def __init__(self, store, data_dir: Path, provider: TtsProvider) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self.provider = provider
        self.identity = provider.identity()
        self._lock = threading.Lock()

    def start(self) -> None:
        self.provider.warm()

    def stop(self) -> None:
        self.provider.close()

    def synthesize_sentence(self, text: str) -> SegmentAudio:
        normalized = normalize_text(text)
        if not normalized:
            raise SynthesisError("朗读失败：这一句没有可朗读的文字")
        cache_key = segment_cache_key(self.identity, normalized)
        params_json = json.dumps(
            self.identity.params, ensure_ascii=False, sort_keys=True
        )

        with self._lock:
            existing = self.store.get_segment(cache_key)
            if existing is not None and existing["status"] == "ready":
                audio_path = existing.get("audio_path")
                if audio_path:
                    path = self.data_dir / audio_path
                    if path.is_file():
                        return SegmentAudio(
                            cache_key=cache_key,
                            path=path,
                            media_type=existing["media_type"] or "audio/wav",
                            duration_ms=existing["duration_ms"] or 0,
                        )

            try:
                result = self.provider.synthesize(
                    normalized, self.identity.voice, self.identity.params
                )
            except Exception as exc:
                message = str(exc).strip() or "本地 TTS 返回了未知错误"
                logger.exception("TTS synthesis failed for cache key %s", cache_key)
                self.store.mark_segment_failed(
                    cache_key=cache_key,
                    engine=self.identity.engine,
                    model=self.identity.model,
                    voice=self.identity.voice,
                    params_json=params_json,
                    text=normalized,
                    error=message,
                )
                raise SynthesisError(f"朗读失败：{message}") from exc

            if not result.audio or result.duration_ms <= 0:
                message = "本地 TTS 没有返回可播放的音频"
                self.store.mark_segment_failed(
                    cache_key=cache_key,
                    engine=self.identity.engine,
                    model=self.identity.model,
                    voice=self.identity.voice,
                    params_json=params_json,
                    text=normalized,
                    error=message,
                )
                raise SynthesisError(f"朗读失败：{message}")

            extension = _MEDIA_EXTENSIONS.get(result.media_type)
            if extension is None:
                message = f"不支持的音频格式：{result.media_type}"
                self.store.mark_segment_failed(
                    cache_key=cache_key,
                    engine=self.identity.engine,
                    model=self.identity.model,
                    voice=self.identity.voice,
                    params_json=params_json,
                    text=normalized,
                    error=message,
                )
                raise SynthesisError(f"朗读失败：{message}")

            relative_path = Path("audio") / cache_key[:2] / f"{cache_key}{extension}"
            target = self.data_dir / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".tmp")
            temporary.write_bytes(result.audio)
            temporary.replace(target)

            self.store.mark_segment_ready(
                cache_key=cache_key,
                engine=self.identity.engine,
                model=self.identity.model,
                voice=self.identity.voice,
                params_json=params_json,
                text=normalized,
                audio_path=relative_path.as_posix(),
                media_type=result.media_type,
                duration_ms=result.duration_ms,
            )
            return SegmentAudio(
                cache_key=cache_key,
                path=target,
                media_type=result.media_type,
                duration_ms=result.duration_ms,
            )
