"""Audio encoding helpers.

Providers produce PCM samples. Long-term cached segments are stored as AAC in
an MP4 container; playback blocks are assembled from those compressed segments.
"""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import wave
from pathlib import Path

AAC_SAMPLE_RATE = 24000
AAC_CHANNELS = 1
AAC_BITRATE = "48k"
AAC_MEDIA_TYPE = "audio/mp4"
AAC_CONTAINER = "mp4"
AAC_CODEC = "aac"


class AudioProcessingError(Exception):
    """Audio could not be encoded or concatenated."""


def encode_wav(samples, sample_rate: int) -> bytes:
    import numpy as np

    array = np.asarray(samples, dtype=np.float32).reshape(-1)
    array = np.clip(array, -1.0, 1.0)
    pcm = (array * 32767.0).astype(np.int16)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(int(sample_rate))
        writer.writeframes(pcm.tobytes())
    return buffer.getvalue()


def silent_wav(duration_ms: int, sample_rate: int = 24000) -> bytes:
    import numpy as np

    frames = int(round(sample_rate * duration_ms / 1000))
    return encode_wav(np.zeros(frames, dtype=np.float32), sample_rate)


def wav_duration_ms(data: bytes) -> int | None:
    """Duration from the WAV frames themselves, independent of metadata."""

    try:
        with wave.open(io.BytesIO(data)) as reader:
            frames = reader.getnframes()
            rate = reader.getframerate()
    except (wave.Error, EOFError, ValueError):
        return None
    if rate <= 0:
        return None
    return round(frames * 1000 / rate)


def _ffmpeg_binary() -> str:
    return os.environ.get("SONBOOK_FFMPEG", "ffmpeg")


def _run_ffmpeg(args: list[str], *, input_bytes: bytes | None = None) -> None:
    try:
        completed = subprocess.run(
            [_ffmpeg_binary(), "-v", "error", "-y", *args],
            input=input_bytes,
            capture_output=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise AudioProcessingError(
            "找不到 ffmpeg，请先安装 ffmpeg 并确保它在 PATH 中"
        ) from exc
    if completed.returncode != 0:
        message = completed.stderr.decode("utf-8", errors="replace").strip()
        raise AudioProcessingError(message or "ffmpeg 音频处理失败")


def transcode_to_aac(
    audio: bytes,
    *,
    sample_rate: int = AAC_SAMPLE_RATE,
    bitrate: str = AAC_BITRATE,
) -> bytes:
    """Encode provider audio (typically WAV) as AAC in an MP4 container."""

    if not audio:
        raise AudioProcessingError("没有可以压缩的音频")
    with tempfile.TemporaryDirectory(prefix="sonbook-audio-") as directory:
        target = Path(directory) / "segment.m4a"
        _run_ffmpeg(
            [
                "-i",
                "pipe:0",
                "-vn",
                "-ac",
                str(AAC_CHANNELS),
                "-ar",
                str(sample_rate),
                "-c:a",
                AAC_CODEC,
                "-b:a",
                bitrate,
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                str(target),
            ],
            input_bytes=audio,
        )
        data = target.read_bytes()
    if not data:
        raise AudioProcessingError("音频压缩后为空")
    return data


def concat_to_aac(
    segments: list[tuple[Path, int, int]],
    *,
    sample_rate: int = AAC_SAMPLE_RATE,
    bitrate: str = AAC_BITRATE,
    pause_ms: int = 0,
) -> bytes:
    """Concatenate compressed segment slices into one AAC block.

    Each item is ``(path, start_ms, duration_ms)``. Source segments may decode
    with codec padding; trimming each slice back to its server-side duration
    keeps the block duration equal to the timeline. When ``pause_ms`` is
    positive, a silent gap of that length is inserted between consecutive
    segments, exactly matching the block timeline.
    """

    if not segments:
        raise AudioProcessingError("没有可以拼接的音频")
    with tempfile.TemporaryDirectory(prefix="sonbook-block-") as directory:
        target = Path(directory) / "block.m4a"
        args: list[str] = []
        filters: list[str] = []
        sources: list[str] = []
        gap_samples = round(pause_ms * sample_rate / 1000) if pause_ms > 0 else 0
        for index, (path, start_ms, duration_ms) in enumerate(segments):
            args.extend(["-i", str(path)])
            start_frame = round(start_ms * sample_rate / 1000)
            frames = start_frame + round(duration_ms * sample_rate / 1000)
            filters.append(
                f"[{index}:a]atrim=start_sample={start_frame}:end_sample={frames},"
                f"asetpts=PTS-STARTPTS[a{index}]"
            )
            sources.append(f"[a{index}]")
            if gap_samples > 0 and index < len(segments) - 1:
                filters.append(
                    f"anullsrc=r={sample_rate}:cl=mono,"
                    f"atrim=end_sample={gap_samples},"
                    f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:"
                    f"channel_layouts=mono,"
                    f"asetpts=PTS-STARTPTS[g{index}]"
                )
                sources.append(f"[g{index}]")
        filters.append(
            "".join(sources) + f"concat=n={len(sources)}:v=0:a=1[out]"
        )
        args.extend(
            [
                "-filter_complex",
                ";".join(filters),
                "-map",
                "[out]",
                "-vn",
                "-ac",
                str(AAC_CHANNELS),
                "-ar",
                str(sample_rate),
                "-c:a",
                AAC_CODEC,
                "-b:a",
                bitrate,
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                str(target),
            ]
        )
        _run_ffmpeg(args)
        data = target.read_bytes()
    if not data:
        raise AudioProcessingError("拼接后的音频为空")
    return data
