#!/usr/bin/env python3
"""Time macOS built-in `say` for each installed zh_CN voice (3 runs each)."""
import json, statistics, subprocess, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = str(ROOT / "bench/text/sample.txt")
VOICES = [
    "Tingting",
    "Eddy (中文（中国大陆）)",
    "Flo (中文（中国大陆）)",
    "Grandma (中文（中国大陆）)",
    "Grandpa (中文（中国大陆）)",
    "Reed (中文（中国大陆）)",
    "Rocko (中文（中国大陆）)",
    "Sandy (中文（中国大陆）)",
    "Shelley (中文（中国大陆）)",
]

def probe(path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", path,
    ], text=True)
    return float(out.strip())

results = []
for voice in VOICES:
    slug = voice.split(" (")[0]
    out = f"/tmp/say_timing_{slug}.aiff"
    walls = []
    for _ in range(3):
        t0 = time.perf_counter()
        subprocess.check_call(["say", "-v", voice, "-f", TEXT, "-o", out])
        walls.append(time.perf_counter() - t0)
    dur = probe(out)
    results.append({
        "voice": voice,
        "audio_seconds": round(dur, 3),
        "walls": [round(w, 3) for w in walls],
        "rtf_median": round(statistics.median(walls) / dur, 3),
    })
    print(json.dumps(results[-1], ensure_ascii=False))

with open(ROOT / "bench/results/say.json", "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=2)
