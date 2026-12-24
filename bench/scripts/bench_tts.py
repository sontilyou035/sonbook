#!/usr/bin/env python3
"""Offline CPU TTS benchmark for Sonbook.

Synthesizes a UTF-8 text file with sherpa-onnx on CPU, reports wall-clock
synthesis time and realtime factor (RTF = wall time / audio duration), and
writes a 16-bit mono WAV of the final (warm) run.

Examples:
  bench/.venv/bin/python bench/scripts/bench_tts.py \
      --engine kokoro --model-dir bench/models/kokoro-multi-lang-v1_1 \
      --text-file bench/text/sample.txt --sid 3 --threads 4 --runs 3 \
      --out bench/samples/kokoro_v1_1_zf_001.wav

  bench/.venv/bin/python bench/scripts/bench_tts.py \
      --engine melo --model-dir bench/models/vits-melo-tts-zh_en \
      --text-file bench/text/sample.txt --threads 4 --runs 3 \
      --out bench/samples/melo_zh_en.wav
"""
import argparse
import json
import os
import time
import wave

import numpy as np
import sherpa_onnx


def build_tts(engine: str, model_dir: str, threads: int, use_dict: bool, debug: bool):
    if engine == "kokoro":
        kokoro = sherpa_onnx.OfflineTtsKokoroModelConfig(
            model=os.path.join(model_dir, "model.onnx"),
            voices=os.path.join(model_dir, "voices.bin"),
            tokens=os.path.join(model_dir, "tokens.txt"),
            lexicon=",".join(
                [
                    os.path.join(model_dir, "lexicon-us-en.txt"),
                    os.path.join(model_dir, "lexicon-zh.txt"),
                ]
            ),
        )
        rule_fsts = ",".join(
            os.path.join(model_dir, f)
            for f in ("date-zh.fst", "number-zh.fst", "phone-zh.fst")
        )
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                kokoro=kokoro,
                num_threads=threads,
                debug=debug,
                provider="cpu",
            ),
            rule_fsts=rule_fsts,
        )
    elif engine == "melo":
        vits = sherpa_onnx.OfflineTtsVitsModelConfig(
            model=os.path.join(model_dir, "model.onnx"),
            lexicon=os.path.join(model_dir, "lexicon.txt"),
            tokens=os.path.join(model_dir, "tokens.txt"),
            dict_dir=os.path.join(model_dir, "dict") if use_dict else "",
        )
        rule_fsts = ",".join(
            os.path.join(model_dir, f) for f in ("date.fst", "number.fst")
        )
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=vits,
                num_threads=threads,
                debug=debug,
                provider="cpu",
            ),
            rule_fsts=rule_fsts,
        )
    else:
        raise ValueError(f"unknown engine: {engine}")

    if not config.validate():
        raise ValueError(f"invalid sherpa-onnx config for engine={engine}")
    return sherpa_onnx.OfflineTts(config)


def write_wav(path: str, samples, sample_rate: int) -> None:
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    x = np.clip(x, -1.0, 1.0)
    pcm = (x * 32767.0).astype(np.int16)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--engine", choices=["kokoro", "melo"], required=True)
    p.add_argument("--model-dir", required=True)
    p.add_argument("--text-file", required=True)
    p.add_argument("--out", required=True, help="WAV output path for the last run")
    p.add_argument("--sid", type=int, default=0)
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--threads", type=int, default=1)
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--warmup", type=int, default=1)
    p.add_argument("--no-dict", action="store_true", help="Do not pass dict_dir")
    p.add_argument("--debug", action="store_true")
    p.add_argument("--json-out", default="")
    p.add_argument("--label", default="")
    args = p.parse_args()

    with open(args.text_file, encoding="utf-8") as f:
        text = f.read().strip()
    model_dir = os.path.abspath(args.model_dir)
    use_dict = not args.no_dict

    t0 = time.perf_counter()
    tts = build_tts(args.engine, model_dir, args.threads, use_dict, args.debug)
    load_s = time.perf_counter() - t0

    # Warm up (loads lazy ORT kernels, allocators, etc.); not reported.
    for _ in range(args.warmup):
        tts.generate(text=text, sid=args.sid, speed=args.speed)

    walls = []
    audio = None
    for _ in range(args.runs):
        t0 = time.perf_counter()
        audio = tts.generate(text=text, sid=args.sid, speed=args.speed)
        walls.append(time.perf_counter() - t0)

    samples = np.asarray(audio.samples, dtype=np.float32).reshape(-1)
    sr = int(audio.sample_rate)
    duration = len(samples) / sr
    write_wav(args.out, samples, sr)

    walls_sorted = sorted(walls)
    med = walls_sorted[len(walls_sorted) // 2] if len(walls) % 2 else (
        walls_sorted[len(walls_sorted) // 2 - 1] + walls_sorted[len(walls_sorted) // 2]
    ) / 2
    result = {
        "label": args.label,
        "engine": args.engine,
        "model_dir": model_dir,
        "text_file": args.text_file,
        "text_chars": len(text),
        "sid": args.sid,
        "speed": args.speed,
        "threads": args.threads,
        "use_dict": use_dict,
        "sample_rate": sr,
        "audio_seconds": round(duration, 3),
        "load_seconds": round(load_s, 3),
        "warmup_runs": args.warmup,
        "timed_runs_wall_seconds": [round(w, 3) for w in walls],
        "median_wall_seconds": round(med, 3),
        "rtf_median": round(med / duration, 3),
        "rtf_min": round(min(walls) / duration, 3),
        "rtf_max": round(max(walls) / duration, 3),
        "out": args.out,
        "python": os.sys.version.split()[0],
        "sherpa_onnx": getattr(sherpa_onnx, "__version__", "unknown"),
        "numpy": np.__version__,
    }
    s = json.dumps(result, ensure_ascii=False, indent=2)
    print(s)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            f.write(s + "\n")


if __name__ == "__main__":
    main()
