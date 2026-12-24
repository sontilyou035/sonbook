"""Small helpers that turn provider samples into playable WAV bytes."""

from __future__ import annotations

import io
import wave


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
