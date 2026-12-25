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
from bisect import insort
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Any, Callable, Protocol

from .audio import (
    AAC_BITRATE,
    AAC_CHANNELS,
    AAC_CODEC,
    AAC_CONTAINER,
    AAC_MEDIA_TYPE,
    AAC_SAMPLE_RATE,
    AudioProcessingError,
    silent_wav,
    transcode_to_aac,
    wav_duration_ms,
)
from .speech_text import has_speakable_text, normalize_text, pronunciation_tag

logger = logging.getLogger("sonbook.tts")

CACHE_KEY_PATTERN = re.compile(r"[0-9a-f]{64}")
SILENCE_DURATION_MS = 250


class SynthesisError(Exception):
    """A sentence could not be synthesized; the message is safe to show."""


class SynthesisCancelled(Exception):
    """A queued background synthesis was dropped before it started."""


class SynthesisPriority(IntEnum):
    """Who is waiting for the single local TTS engine.

    Lower values go first: a user click or jump must not wait behind a
    client's next-block prefetch, and neither may wait behind the background
    pre-generation queue.
    """

    USER = 0
    PREFETCH = 1
    BACKGROUND = 2


_PRIORITY_NAMES = {
    "user": SynthesisPriority.USER,
    "prefetch": SynthesisPriority.PREFETCH,
    "background": SynthesisPriority.BACKGROUND,
}


def parse_synthesis_priority(value: str) -> SynthesisPriority:
    priority = _PRIORITY_NAMES.get(value.strip().lower())
    if priority is None:
        raise ValueError(
            "priority 只能是 user、prefetch 或 background"
        )
    return priority


class CacheKeyLocks:
    """Serializes work on the same cache key across TTS service instances.

    Foreground and background synthesis use separate providers so neither can
    hold the other's scheduling slot, but they share one cache. Without this
    per-key lock, both could synthesize the same sentence at once and race to
    write the same audio file.
    """

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def for_key(self, cache_key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(cache_key)
            if lock is None:
                lock = threading.Lock()
                self._locks[cache_key] = lock
            return lock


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


def segment_cache_key(identity: TtsIdentity, normalized_text: str) -> str:
    payload = {
        "engine": identity.engine,
        "model": identity.model,
        "voice": identity.voice,
        "params": identity.params,
        "encoding": {
            "container": AAC_CONTAINER,
            "codec": AAC_CODEC,
            "bitrate": AAC_BITRATE,
            "sample_rate": AAC_SAMPLE_RATE,
            "channels": AAC_CHANNELS,
        },
        "text": normalized_text,
    }
    tone_tag = pronunciation_tag(normalized_text)
    if tone_tag:
        payload["pronunciation"] = tone_tag
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SegmentAudio:
    cache_key: str
    path: Path
    duration_ms: int


class TtsService:
    """Synthesizes sentences once, persists the audio, and reuses it."""

    def __init__(
        self,
        store,
        data_dir: Path,
        provider: TtsProvider,
        *,
        key_locks: CacheKeyLocks | None = None,
    ) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self.provider = provider
        self.identity = provider.identity()
        self.key_locks = key_locks
        self._condition = threading.Condition()
        self._active = False
        self._waiters: list[tuple[int, int]] = []
        self._next_ticket = 0

    def start(self) -> None:
        self.provider.warm()

    def stop(self) -> None:
        self.provider.close()

    def _ready_segment(self, cache_key: str) -> SegmentAudio | None:
        existing = self.store.get_segment(cache_key)
        if existing is None or existing["status"] != "ready":
            return None
        audio_path = existing.get("audio_path")
        if not audio_path:
            return None
        path = self.data_dir / audio_path
        if not path.is_file():
            return None
        return SegmentAudio(
            cache_key=cache_key,
            path=path,
            duration_ms=existing["duration_ms"] or 0,
        )

    def synthesize_sentence(
        self,
        text: str,
        *,
        priority: SynthesisPriority = SynthesisPriority.USER,
        should_cancel: Callable[[], bool] | None = None,
    ) -> SegmentAudio:
        normalized = normalize_text(text)
        speakable = has_speakable_text(normalized)
        # Punctuation-only fragments (for example a decorative "——") are
        # displayed but become a short silent segment instead of failing TTS.
        cache_text = normalized if speakable else ""
        cache_key = segment_cache_key(self.identity, cache_text)
        params_json = json.dumps(
            self.identity.params, ensure_ascii=False, sort_keys=True
        )

        # A cache hit must not wait behind a long synthesis (for example a
        # client prefetching the next playback block).
        cached = self._ready_segment(cache_key)
        if cached is not None:
            return cached
        if not speakable:
            return self._synthesize_silence(normalized, cache_key, params_json)

        key_lock = (
            self.key_locks.for_key(cache_key)
            if self.key_locks is not None
            else None
        )
        if key_lock is not None:
            key_lock.acquire()
        try:
            cached = self._ready_segment(cache_key)
            if cached is not None:
                return cached
            self._acquire(priority, should_cancel)
            try:
                cached = self._ready_segment(cache_key)
                if cached is not None:
                    return cached
                return self._synthesize_and_store(
                    normalized, cache_key, params_json
                )
            finally:
                self._release()
        finally:
            if key_lock is not None:
                key_lock.release()

    def _synthesize_silence(
        self, normalized: str, cache_key: str, params_json: str
    ) -> SegmentAudio:
        try:
            compressed = transcode_to_aac(
                silent_wav(SILENCE_DURATION_MS, AAC_SAMPLE_RATE)
            )
        except AudioProcessingError as exc:
            message = f"静音片段生成失败：{exc}"
            logger.exception(
                "AAC encoding failed for silent cache key %s", cache_key
            )
            self._record_failure(cache_key, normalized, params_json, message)
            raise SynthesisError(f"朗读失败：{message}") from exc

        relative_path = Path("audio") / cache_key[:2] / f"{cache_key}.m4a"
        target = self.data_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f"{target.name}.{threading.get_ident()}.tmp")
        temporary.write_bytes(compressed)
        temporary.replace(target)

        self.store.mark_segment_ready(
            cache_key=cache_key,
            engine=self.identity.engine,
            model=self.identity.model,
            voice=self.identity.voice,
            params_json=params_json,
            text=normalized,
            audio_path=relative_path.as_posix(),
            media_type=AAC_MEDIA_TYPE,
            duration_ms=SILENCE_DURATION_MS,
        )
        return SegmentAudio(
            cache_key=cache_key,
            path=target,
            duration_ms=SILENCE_DURATION_MS,
        )

    def _acquire(
        self,
        priority: SynthesisPriority,
        should_cancel: Callable[[], bool] | None,
    ) -> None:
        with self._condition:
            ticket = self._next_ticket
            self._next_ticket += 1
            waiter = (int(priority), ticket)
            insort(self._waiters, waiter)
            while True:
                if should_cancel is not None and should_cancel():
                    self._waiters.remove(waiter)
                    self._condition.notify_all()
                    raise SynthesisCancelled("background synthesis cancelled")
                if not self._active and self._waiters[0] == waiter:
                    self._waiters.pop(0)
                    self._active = True
                    if should_cancel is not None and should_cancel():
                        self._active = False
                        self._condition.notify_all()
                        raise SynthesisCancelled(
                            "background synthesis cancelled"
                        )
                    return
                self._condition.wait(
                    timeout=0.2 if should_cancel is not None else None
                )

    def _release(self) -> None:
        with self._condition:
            self._active = False
            self._condition.notify_all()

    def _record_failure(
        self,
        cache_key: str,
        normalized: str,
        params_json: str,
        message: str,
    ) -> None:
        self.store.mark_segment_failed(
            cache_key=cache_key,
            engine=self.identity.engine,
            model=self.identity.model,
            voice=self.identity.voice,
            params_json=params_json,
            text=normalized,
            error=message,
        )

    def _synthesize_and_store(
        self, normalized: str, cache_key: str, params_json: str
    ) -> SegmentAudio:
        try:
            result = self.provider.synthesize(
                normalized, self.identity.voice, self.identity.params
            )
        except Exception as exc:
            message = str(exc).strip() or "本地 TTS 返回了未知错误"
            logger.exception("TTS synthesis failed for cache key %s", cache_key)
            self._record_failure(cache_key, normalized, params_json, message)
            raise SynthesisError(f"朗读失败：{message}") from exc

        if not result.audio or result.duration_ms <= 0:
            message = "本地 TTS 没有返回可播放的音频"
            self._record_failure(cache_key, normalized, params_json, message)
            raise SynthesisError(f"朗读失败：{message}")

        duration_ms = result.duration_ms
        from_wav = wav_duration_ms(result.audio)
        if from_wav is not None:
            duration_ms = from_wav
        try:
            compressed = transcode_to_aac(result.audio)
        except AudioProcessingError as exc:
            message = f"音频压缩失败：{exc}"
            logger.exception("AAC encoding failed for cache key %s", cache_key)
            self._record_failure(cache_key, normalized, params_json, message)
            raise SynthesisError(f"朗读失败：{message}") from exc

        relative_path = Path("audio") / cache_key[:2] / f"{cache_key}.m4a"
        target = self.data_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(
            f"{target.name}.{threading.get_ident()}.tmp"
        )
        temporary.write_bytes(compressed)
        temporary.replace(target)

        self.store.mark_segment_ready(
            cache_key=cache_key,
            engine=self.identity.engine,
            model=self.identity.model,
            voice=self.identity.voice,
            params_json=params_json,
            text=normalized,
            audio_path=relative_path.as_posix(),
            media_type=AAC_MEDIA_TYPE,
            duration_ms=duration_ms,
        )
        return SegmentAudio(
            cache_key=cache_key,
            path=target,
            duration_ms=duration_ms,
        )
