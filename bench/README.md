# Sonbook — local Chinese TTS feasibility benchmark

Run date: 2026-12-24 (Asia/Shanghai)

All speech synthesis was **local CPU** (macOS `say` / sherpa-onnx ONNX Runtime CPU). No cloud TTS service was used. No global installs: Python packages live in `bench/.venv`, models under `bench/models`.

## Host / environment

| Item | Value |
|---|---|
| OS | macOS 15.7.9 (build 24G830), x86_64 |
| CPU | Intel Core i5-8500 @ 3.00 GHz, 6 cores / 6 threads |
| RAM | 16 GB |
| Python | 3.13.5 |
| ffmpeg / ffprobe | 7.1.1 at `/usr/local/bin` |
| venv | `bench/.venv` (97 MB) |
| sherpa-onnx | 2.0.4 (`sherpa-onnx-core` 2.0.4) |
| numpy | 2.5.5 |
| pip | 26.3.1 |

`sherpa-onnx==2.0.4` has a cp313 macOS x86_64 wheel and works on Python 3.13.5. numpy is not pulled in automatically; it is needed for sample handling and was installed explicitly.

## Result summary

RTF = wall-clock synthesis time / produced audio duration (lower is faster). RTF columns exclude model load and use 1 warm-up followed by the median of 3 timed runs.

| Engine | Model / voice | Sample rate | 90-char wall | Audio duration | **RTF** | Peak RSS |
|---|---|---|---|---|---|---|
| macOS `say` | `Tingting` (primary built-in) | 22.05 kHz | 1.122 s | 20.439 s | **0.055** | n/a |
| macOS `say` | Eloquence voices (Eddy, Flo, …) | 22.05 kHz | ~0.74 s | ~17.48 s | **~0.042** | n/a |
| sherpa-onnx Kokoro | `kokoro-multi-lang-v1_1`, sid 3 (`zf_001`), 4 threads | 24 kHz | 7.060 s | 19.270 s | **0.366** | ~691 MiB |
| sherpa-onnx MeloTTS | `vits-melo-tts-zh_en`, 4 threads | 44.1 kHz | 3.771 s | 15.337 s | **0.246** | ~415 MiB |

`say` timings are for the whole `say` process (Apple's tool offers no separate synthesis-only timing); they include process startup and voice loading. Kokoro/Melo timings are pure `generate()` time in-process; model init took ~2–5 s warm (up to ~7.3 s on the first cold run). Peak RSS is `/usr/bin/time -l` max RSS for load + one synthesis.

Implication for a 1-hour book at the measured rates (single process, excluding load): `say` ≈ 3.3 min, Melo ≈ 14.8 min, Kokoro ≈ 22.0 min.

## Sample text (same for all engines)

90 Unicode characters / 270 UTF-8 bytes (`bench/text/sample.txt`):

> 减少饮食添加的精制糖，让胰岛素降下来而逐渐改变内分泌和脑神经的回路，从身体转化能量、搭建器官组织和发挥作用的分子代谢层面着手，可能是现代人自我疗愈和改善体质，最容易也最有效的起点。

Two additional texts were used for robustness checks:

- `bench/text/long.txt`: 225 chars, 2 paragraphs, taken from chapter 21 ("搭配断糖的健康饮食原则") of the project EPUB; includes "50克".
- `bench/text/edge.txt`: 110 chars, mixed Chinese/English/numbers (`110`, `18601200909`, `2025年6月18号`, `50克`, `1碗`, "machine learning", "What do you think？") to exercise text normalization.

## 1) macOS built-in `say`

`say -v '?' | grep zh_CN` found 9 voices:

```
Eddy (中文（中国大陆）)     Flo (中文（中国大陆）)       Grandma (中文（中国大陆）)
Grandpa (中文（中国大陆）)  Reed (中文（中国大陆）)      Rocko (中文（中国大陆）)
Sandy (中文（中国大陆）)    Shelley (中文（中国大陆）)   Tingting
```

**Voice actually used: `Tingting`**, Apple's standard Mandarin (zh_CN) voice. It is the only conventional Mandarin voice installed; the other eight are Apple's multi-locale Eloquence voices (the same eight names appear for every language; community voice lists, e.g. [AppleVis](https://applevis.com/guides/deep-dive-voiceover-settings-ios-ipados) and [macos-speech-server](https://github.com/niieani/macos-speech-server) list them as Eloquence). They sound distinctly legacy/formant-synthetic versus Tingting, so I kept Tingting as the primary built-in voice. No Enhanced/Premium Chinese voice was installed. One MP3 per voice is included so this call can be checked by ear.

```bash
cd /Users/wenlong.chen/code/sonbook
mkdir -p bench/samples

say -v Tingting -f bench/text/sample.txt -o /tmp/say_Tingting.aiff
ffmpeg -y -i /tmp/say_Tingting.aiff -codec:a libmp3lame -b:a 128k -ac 1 bench/samples/say_Tingting.mp3
```

`say` output is mono 16-bit AIFF at 22.05 kHz. The AIFF intermediates were removed after MP3 conversion.

Timing (3 runs per voice; full process wall time; file `bench/results/say.json`, script `bench/scripts/bench_say.py`):

| Voice | Audio | Median wall | RTF |
|---|---|---|---|
| Tingting | 20.439 s | 1.122 s | 0.055 |
| Eddy | 17.497 s | 0.740 s | 0.042 |
| Flo | 17.480 s | 0.745 s | 0.043 |
| Grandma | 17.480 s | 0.718 s | 0.041 |
| Grandpa | 17.469 s | 0.749 s | 0.043 |
| Reed | 17.497 s | 0.748 s | 0.043 |
| Rocko | 17.497 s | 0.737 s | 0.042 |
| Sandy | 17.452 s | 0.754 s | 0.043 |
| Shelley | 17.480 s | 0.752 s | 0.043 |

## 2) sherpa-onnx on CPU

### Setup and models

```bash
cd /Users/wenlong.chen/code/sonbook
python3 -m venv bench/.venv
bench/.venv/bin/python -m pip install --upgrade pip
bench/.venv/bin/pip install "sherpa-onnx==2.0.4" numpy

mkdir -p bench/models && cd bench/models

# Kokoro v1.1-zh (the Chinese/multilingual Kokoro v1.1 asset)
curl -sSL -O https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_1.tar.bz2
tar xjf kokoro-multi-lang-v1_1.tar.bz2

# Fallback / comparison: MeloTTS zh_en
curl -sSL -O https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2
tar xjf vits-melo-tts-zh_en.tar.bz2
```

Both archives downloaded successfully from the `tts-models` release (GitHub). Download times on this host: Kokoro 118 s, Melo 73 s. Archives were removed after successful extraction; only extracted model directories remain.

| Model | Archive source | Archive size | Extracted | Largest file | Sample rate | Speakers |
|---|---|---|---|---|---|---|
| `kokoro-multi-lang-v1_1` | [sherpa-onnx tts-models](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_1.tar.bz2) | 364,855,331 B (348 MiB) | 419 MB | `model.onnx` 325,561,476 B | 24 kHz | 103 |
| `vits-melo-tts-zh_en` | [sherpa-onnx tts-models](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2) | 167,218,472 B (159 MiB) | 198 MB | `model.onnx` 170,429,550 B | 44.1 kHz | 1 female |

### 2a) Kokoro v1.1-zh (preferred candidate)

There is no separate `...-zh` archive: the asset is `kokoro-multi-lang-v1_1.tar.bz2`, and the model inside it is **kokoro v1.1-zh**, upstream [hexgrad/Kokoro-82M-v1.1-zh](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh). It supports Chinese + English. The sherpa-onnx model page (with the speaker map) is [kokoro-multi-lang-v1_1](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/kokoro-multi-lang-v1_1.html).

Speaker IDs: English `af`/`bf` sids 0–2; Chinese female `zf_001…zf_099` sids 3–57; Chinese male `zm_009…zm_100` sids 58–102. **The default `sid=0` is an English (American female) voice, not a Chinese one.** I used `sid=3` (`zf_001`) for the primary Chinese sample and `sid=58` (`zm_009`) for a male alternative.

```bash
bench/.venv/bin/python bench/scripts/bench_tts.py \
  --engine kokoro --model-dir bench/models/kokoro-multi-lang-v1_1 \
  --text-file bench/text/sample.txt --sid 3 --threads 4 --runs 3 --warmup 1 \
  --out bench/samples/kokoro_v1_1_sid3_zf_001.wav \
  --json-out bench/results/kokoro_v1_1_sid3_t4.json
```

Config used (see `bench/scripts/bench_tts.py`):

```python
sherpa_onnx.OfflineTtsConfig(
    model=sherpa_onnx.OfflineTtsModelConfig(
        kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
            model=".../model.onnx",
            voices=".../voices.bin",
            tokens=".../tokens.txt",
            lexicon=".../lexicon-us-en.txt,.../lexicon-zh.txt",
        ),
        num_threads=4,
    ),
    rule_fsts=".../date-zh.fst,.../number-zh.fst,.../phone-zh.fst",
)
```

In sherpa-onnx 2.0.4 the `data_dir`/`dict_dir` fields are deprecated/ignored for Kokoro; the lexicon plus rule FSTs are the active frontend. Passing `data_dir` prints a warning and has no effect.

Thread scaling with the 90-char sample (same 4-thread config, 1 warm-up + median of 3):

| Threads | Median wall | Audio | RTF |
|---|---|---|---|
| 1 | 17.932 s | 19.268 s | 0.931 |
| 2 | 10.922 s | 19.269 s | 0.567 |
| **4** | **7.060 s** | 19.270 s | **0.366** |
| 6 | 7.763 s | 19.279 s | 0.403 |

4 threads is the sweet spot on this 6-thread i5-8500. More threads did not help.

Robustness / consistency:

| Text | Chars | Audio | Median wall | RTF |
|---|---|---|---|---|
| `sample.txt` | 90 | 19.270 s | 7.060 s | 0.366 |
| `long.txt` (2 paragraphs) | 225 | 46.071 s | 19.052 s | 0.414 |
| `edge.txt` (numbers/English) | 110 | 18.705 s | 8.168 s | 0.437 (single run) |

The long two-paragraph excerpt synthesized without error as one call; the longer/mixed text is ~13% slower per audio second than the short clean text. Whether paragraph breaks produce the desired pauses needs a listening check.

### 2b) MeloTTS zh_en (fallback / comparison)

Model converted from [myshell-ai/MeloTTS-Chinese](https://huggingface.co/myshell-ai/MeloTTS-Chinese); docs: [vits-melo-tts-zh_en](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/vits.html). Single female speaker, Chinese + English, 44.1 kHz.

```bash
bench/.venv/bin/python bench/scripts/bench_tts.py \
  --engine melo --model-dir bench/models/vits-melo-tts-zh_en \
  --text-file bench/text/sample.txt --threads 4 --runs 3 --warmup 1 \
  --out bench/samples/melo_zh_en_t4.wav \
  --json-out bench/results/melo_zh_en_t4.json
```

Config uses `OfflineTtsVitsModelConfig` with `model.onnx`, `lexicon.txt`, `tokens.txt` (and, for compatibility, `dict_dir`; 2.0.4 logs that `dict_dir` is ignored) plus `rule_fsts="date.fst,number.fst"`.

| Text | Chars | Audio | Median wall | RTF |
|---|---|---|---|---|
| `sample.txt` | 90 | 15.337 s | 3.771 s | 0.246 |
| `long.txt` | 225 | 38.190 s | 9.915 s | 0.260 |
| `edge.txt` | 110 | 15.698 s | 4.094 s | 0.261 (single run) |

Melo is ~1.5× faster than Kokoro here and its output is 44.1 kHz; it also produces shorter audio for the same text (faster speaking rate).

## Observed issues

1. **Kokoro silently drops digits unless rule FSTs are enabled.** With only the lexicon config, the log contained `OOV word skipped: '50'` for the long text, i.e. "50克" would lose "50". The final script always enables `date-zh.fst, number-zh.fst, phone-zh.fst`; with those, the edge test (110, 18601200909, 2025年6月18号, 50克, 1碗) produced **no** OOV warnings. Treat this as mandatory for user content containing numbers.
2. **Some punctuation is still OOV and is skipped** by both engines: Kokoro logs `（`, `）` and `——` as skipped (Melo: `（`, `）`, `—`) even with FSTs. This may slightly affect pauses/prosody. A pre-normalization step (e.g. replace parentheses/em dashes with commas) is advisable if that matters.
3. **English inside Chinese**: the edge text's English words ("machine learning", "What do you think") produced no OOV warnings in either engine. Actual English pronunciation quality was not verified here — listen to `*_edge_mixed.*`.
4. **Kokoro speaker 0 is English.** Use sids 3–57 for Chinese female or 58–102 for Chinese male; otherwise a Chinese sentence is spoken by an English voice.
5. **Deprecation warnings**: sherpa-onnx 2.0.4 ignores Kokoro's `data_dir` and VITS's `dict_dir` (`... you don't need to provide dict_dir ... Ignore it`). The Melo path still passes `dict_dir`; it is harmless but can be removed. The benchmark JSON has a `use_dict` field that is only meaningful for the Melo/VITS branch.
6. **Model load is extra**: RTF excludes model initialization. Expect ~2–5 s per process (Kokoro first cold load ~7.3 s). Keep the `OfflineTts` object alive across chunks in the app instead of spawning per paragraph.
7. **`say --data-format` is not supported** on this macOS for these voices (it errors "This synthesizer does not support data format specifications"); use default AIFF then transcode, as done here.

## Recommendation

Based on the brief's preference and the measured results:

- **Default neural engine: Kokoro v1.1-zh**, model `kokoro-multi-lang-v1_1` (upstream `hexgrad/Kokoro-82M-v1.1-zh`), Chinese female `sid=3` (`zf_001`) — or male `sid=58` (`zm_009`). It is the newest/best-fitting Chinese+English sherpa-onnx candidate tested, has 55 Chinese female + 45 Chinese male voices, and runs at RTF ~0.37 on 4 threads (≈22 min per hour of audio). Enable the date/number/phone rule FSTs.
- **Speed/footprint fallback: MeloTTS zh_en** (`vits-melo-tts-zh_en`), one female voice, RTF ~0.25, 44.1 kHz. Faster and simpler to configure, but fewer voices and an older model.
- **Instant fallback: macOS `say` with Tingting**, RTF ~0.05 with zero model download, but it is a compact system voice and the other installed zh_CN voices are legacy Eloquence voices.

Caveat: **I could not judge voice naturalness** (the core decision criterion) programmatically. The samples are provided precisely so the human can A/B them. I would not commit to an engine purely from these numbers. If CPU cost of ~22 min per audio-hour is acceptable, start with Kokoro; if not, Melo or `say` are the fallbacks.

Not tested, for future consideration: the `kokoro-int8-multi-lang-v1_1.tar.bz2` variant (147,052,523 B, smaller/faster potential quality trade-off) and the `sherpa-onnx-zipvoice-*-zh-en-*` models in the same release.

## Samples and artifacts

Playable MP3s are 128 kbps mono (converted from the WAVs with ffmpeg). WAVs are retained for the neural engines; `say` samples are MP3-only (AIFF intermediates removed).

| Path | Engine / voice | Text |
|---|---|---|
| `samples/say_Tingting.mp3` | macOS `say`, Tingting | sample |
| `samples/say_{Eddy,Flo,Grandma,Grandpa,Reed,Rocko,Sandy,Shelley}.mp3` | macOS `say`, Eloquence voices | sample |
| `samples/kokoro_v1_1_sid3_zf_001.mp3` / `.wav` | Kokoro, sid 3 (zf_001) | sample |
| `samples/kokoro_v1_1_sid58_zm_009.mp3` / `.wav` | Kokoro, sid 58 (zm_009, male) | sample |
| `samples/kokoro_v1_1_sid3_zf_001_long.mp3` / `.wav` | Kokoro, sid 3 | long (2 paragraphs) |
| `samples/kokoro_v1_1_edge_mixed.mp3` / `.wav` | Kokoro, sid 3 | edge (numbers/English) |
| `samples/melo_zh_en_t4.mp3` / `.wav` | MeloTTS zh_en | sample |
| `samples/melo_zh_en_long.mp3` / `.wav` | MeloTTS zh_en | long |
| `samples/melo_edge_mixed.mp3` / `.wav` | MeloTTS zh_en | edge |

Convert the neural-engine WAVs to the delivered MP3s with:

```bash
for f in bench/samples/kokoro_*.wav bench/samples/melo_*.wav; do
  ffmpeg -y -hide_banner -loglevel error -i "$f" -codec:a libmp3lame -b:a 128k -ac 1 "${f%.wav}.mp3"
done
```

Machine-readable timing data is in `bench/results/*.json`; raw sherpa-onnx stderr logs (including OOV warnings) are in `bench/logs/`; input texts are in `bench/text/`; the benchmark scripts are `bench/scripts/bench_tts.py` and `bench/scripts/bench_say.py`.

The original benchmark run modified nothing outside `bench/` (including `docs/architecture.md`); the 2026-12-25 optimization section below is the later exception. Model archives were deleted after extraction; re-download commands are above.

## Standard passage and naturalness optimization (2026-12-25)

The owner asked for a standard Chinese passage to A/B the reading voice, and for
less stiff phrasing / fewer bad sentence breaks.

- Standard text: [`docs/voice-standard-zh.txt`](../docs/voice-standard-zh.txt)
  (five paragraphs, about 104 s at speed 1.0). It contains dialogue, quotes,
  an em dash, parentheses, a date, `℃`, English words, and a final parenthetical
  sentence.
- A matching EPUB for testing inside the app: [`docs/voice-standard.epub`](../docs/voice-standard.epub).
- Comparison script: [`scripts/voice_standard.py`](scripts/voice_standard.py)
  (`kokoro`, `variants`, `zipvoice`, or `all`).
- The local audition page is `samples/voice-standard/index.html`; audio files
  are local/ignored as before.

### Text problems fixed in the app

Kokoro's lexicon silently skipped `%`, `℃`, `kg`/`ml`/`mg`, and the book's
`——` characters. The reader's EPUB also inserted spaces inside Chinese words
(for example `疗 愈`). Both were TTS-layer issues rather than punctuation the
author wrote.

`src/sonbook/speech_text.py` now expands `%` to “百分之…”, `℃` to “摄氏度”,
ranges/ratios/fractions and common units to spoken forms, maps `→`/`×` and
converts em dashes and full-width parentheses to pauses. It removes unspoken
quotes/book-title marks and spaces between Chinese characters, while keeping
English word spacing. A punctuation-only sentence such as `——` becomes a
250 ms cached silent segment instead of failing the whole-book job.

It also spells out English abbreviations that Kokoro's lexicon lacks. The
book's missing uppercase tokens included `USDA` (29×), `mTOR` (28×), `ATP`
(15×), `LDL` (11×), `DNA` (9×), `OMAD` (8×), `HDL`, `IGF-1`, `MCT`, `NSAIDs`,
`VLDL`, `BMI`, `TMAO`, `HHS`, `BBC`, `MRI`, `IBD`, `FMT`, `NBA`, `IU`, `NADH`,
`OCCAM`, `PMS`, `CIP`, `ISBN`, `CH3`, `SARS-CoV-2` and others. They are now
spoken as letter names (`U S D A`, `L D L`, …), while lexicon-supported words
and intentional wordplay (`AI`, `COVID`, `SARS`, `MAD`, `SAD`, `TOR`, `OK`)
are left unchanged. `mTOR` is rendered `m TOR` (the lexicon has `tor`), and the
`LED`/`GI`/`AB` acronyms get explicit spoken forms. This is a curated table for
the known health-book vocabulary, not a generic all-caps splitter; new acronyms
need adding if they are silently skipped.

### What controls Kokoro's internal breaks

With one sentence per call, Kokoro still splits internally at punctuation:

1. split after every `, . ! ? ; :`;
2. merge short pieces until at least `min_words_in_sentence` (default 5);
3. split a piece longer than `max_words_in_sentence` (default 20).

The callback fires once per resulting internal chunk; it is not a word or
sentence timestamp for the caller. Passing a whole paragraph therefore does
**not** automatically preserve cross-sentence context unless the merge rule
combines those sentences into one chunk.

`GenerationConfig.extra` controls these two values. Important Python binding
quirk: assign a fresh dict (`gen.extra = {"min_words_in_sentence": "...", ...}`);
`gen.extra["key"] = value` silently leaves `extra` empty. Setting both values
to 1000 merges a typical long sentence into one internal chunk; a per-sentence
call can then still produce sentence-accurate highlight.

Measured on the standard passage (all with the new text normalization and the
script's per-sentence/per-paragraph 150 ms/300 ms pauses):

| Sample | Internal split | Audio |
|---|---|---|
| `kokoro_zf001_sentence_150ms` | default 5/20 | 107.5 s |
| `kokoro_zf001_sentence_balanced` | 20/200 | 93.5 s |
| `kokoro_zf001_sentence_coherent` | 1000/1000 | 87.2 s |
| `kokoro_zf001_paragraph_coherent` | 1000/1000, paragraph input | 77.3 s |

The reduction is mostly chunk-boundary pause. This is an ear decision: coherent
may sound smoother, or too rushed. The app currently keeps the default 5/20,
per-sentence synthesis; the samples are offered as candidates.

### First-sentence split

The app splits a chapter's first long sentence at its first comma for fast
start. On the real chapter-3 first sentence, two separate calls and one whole
call both produced 11.7 s of audio. The forced split does not appear to be the
main cause of flatness; it is still offered as an A/B in the audition page.

### ZipVoice rerun

On the same machine, the ZipVoice paragraph run produced 95.1 s of audio in
about 10 minutes (measured per-paragraph RTF 3.1–8.9). It is not a candidate for
the default realtime path; it could only be an optional, slow, background
pre-generation engine.

### Contextual tone and pronunciation overrides (2026-12-25, later)

The owner singled out this standard sentence:

> 那时我不懂，只觉得等待漫长；如今才明白，许多好东西都需要时间。

and asked for “懂” and the “白” in “明白” to be first tone in speech rather than
the isolated-character tones (懂 3, 白 2). The request came with the caveat
“语气就是正常人说话”, using the example of question-particle “啊” changing to
second tone.

Kokoro's Chinese lexicon is phrase/character based and already contains some
sandhi or neutral forms (`你好` 2+3, `可以` 2+3, `什么`/`怎么` with neutral
second syllable, `觉得` with neutral second syllable), but it has:

- no `明白` entry, so it reads 明2 + 白2; natural Mandarin usually has 白
  neutral (tone 5);
- no `不懂` entry, so it reads 不4 + 懂3; the owner requested 懂 as tone 1;
- no general tone-sandhi/neutral-tone processor; this needs a custom lexicon
  or a separate tokenization path.

Added:

- `src/sonbook/tts_pronunciation_zh.txt`, loaded after the built-in lexicon by
  `KokoroTtsProvider`. Current entries map `明白` to 明2+白1 and `不懂` to
  不4+懂1 (the owner's literal request). Verified with Kokoro debug logs:
  `Lexicon matched: '不懂' -> 'ㄅ ㄨ 4 ㄉ 中 1'` and the analogous `明白`.
- `PRONUNCIATION_VERSION` plus a per-text `pronunciation_tag` in
  `speech_text.py`; `segment_cache_key` only adds the tag for text containing
  an overridden phrase, so unaffected segments keep their cached audio.
- Tone A/B clips for that sentence in the audition page: original (懂3/白2),
  literal request (懂1/白1), natural reference (懂3/白5), and mixed (懂1/白5).
  The standard test book uses the literal request.

The main book's background generation was paused while this tone experiment is
being evaluated; the standard test book is generated separately. If “一声”
was meant as natural neutral/light tone rather than literal tone 1, switching
the lexicon entries and bumping `PRONUNCIATION_VERSION` will make only affected
cached segments regenerate.

### Cai Yu reference and local ZipVoice clone (2026-12-25, later still)

The owner supplied a 11:56 episode of 《蔡钰·商业参考》 (44.1 kHz stereo,
~130 kbps) and its PDF. The article is about 2,695 CJK characters; the audio
is a human read of the article with small spoken additions, while the PDF's
comments section is not in the audio. Analysis of the reference (speech-only
rate computed after `-40 dB` silence detection):

| Metric | Cai Yu reference | Kokoro zf_001 standard sample |
|---|---|---|
| F0 median | ~188–198 Hz | ~264–269 Hz |
| F0 variation (SD) | ~3.7–5.4 semitones | ~2.7–3.5 semitones |
| Active speech rate | ~263 CJK/min | ~265 CJK/min |
| Pause median / count | ~0.32 s / 19 per min | ~0.21 s / 27 per min |
| Integrated loudness | -15.8 LUFS | -24.4 LUFS |
| Format | 44.1 kHz stereo MP3 | 24 kHz mono WAV; app was AAC 48 kbps at analysis time, now lossless WAV |

The pitch and timbre gap is larger than the speech-rate gap. After the owner
selected route 2 and confirmed personal-use permission, a 9.85 s clean
reference was cut from the article beginning (intro music and greeting removed;
`reference.wav`/`reference.txt` kept under `data/voice_refs/caiyu/`). ZipVoice
zero-shot cloning gave median F0 ~195–202 Hz, much closer than Kokoro. The
owner preferred speed 1.0 (ZipVoice's default was also reasonable in timing;
speed 0.86 added more pauses but was not chosen) and noted a metallic friction
texture.

Noise investigation:

- Downloaded the unquantized FP32 ZipVoice-Distill `fm_decoder.onnx` (455 MB)
  and `text_encoder.onnx` (17 MB) from `k2-fsa/ZipVoice`, and generated the same
  reference/text at speed 1.0 as an A/B against the int8 model.
- `samples/reference-voice/fp32.html` compares int8 vs FP32 on both the
  reference text and the standard paragraph. The FP32 model was then stashed in
  `data/models/zipvoice-distill-fp32-zh-en-emilia/` and selected through
  `data/tts.json` (`{"provider": "zipvoice"}`); the app started with the clone
  provider for testing. The owner subsequently confirmed that FP32 reduced the
  metallic texture enough to meet their requirements.
- MOSS-TTS-Nano was not integrated: `torch==2.7.0` has no installable wheel in
  the current Intel Mac/Python 3.13 environment.
- Known limits at this checkpoint: (a) ZipVoice output has little/no
  punctuation pause at speed 1.0, unlike the human reference (enumeration marks
  were later handled separately); (b) the metallic
  texture is reduced in FP32 and has been accepted by the owner; (c) the main book's
  background generation remains paused, and switching provider invalidates the
  old Kokoro cache for that book if it is later resumed.

### App audio "沙沙" noise fix (same day, later)

The owner reported a persistent hiss in the standard test book even though the
FP32 page samples were clean. The FP32 cache key matched the standard book, so
the model/precision was not the difference. A same-take A/B showed:

- Raw FP32 WAV and single-pass MP3 128k: clean to the owner's ear.
- App's single-segment preview was actually returned directly from the cached
  **AAC 48 kbps** segment; multi-segment playback blocks re-encoded AAC again.
- The page had used a single lossy encode, while the App had used a lower-bitrate
  encode and potentially a second lossy pass.

The disk audio path was changed to lossless WAV for both segments and playback
blocks: no AAC/MP3 transcoding occurs after the provider returns audio, and
`audio/wav` is served. This increases storage to roughly 2.9 MB/minute of audio
(GB-scale for a long book) but removes codec noise and encoder-delay concerns.
The main book remains paused; the standard test book was regenerated with the
new format for verification. See ADR-0006.

### Numbers and enumeration pronunciation (same day, later still)

The owner reported that the standard text's dates/temperature/duration
(“2025年12月25日”, “3.5℃”, “15分钟”) were not spoken, and that “AI、long COVID”
came out as “ailong”. Root causes:

- Kokoro's Chinese number/date FST has no equivalent in ZipVoice; the shared
  normalization left Arabic digits in the text, and ZipVoice skips them.
- ZipVoice's own sentence splitter merges short punctuation-delimited chunks
  and concatenates them without inserting silence, so `、` is inaudible.

Fixes:

- `speech_text.normalize_text` now reads numbers in Chinese (4-digit years
  digit-by-digit; otherwise `cn2an.an2cn` cardinal/decimal). New dependency:
  `cn2an==0.5.24`.
- `ZipVoiceTtsProvider` splits normalized text at every `、`, synthesizes the
  pieces separately, and inserts 200 ms of silence between them. The pause
  value participates in the provider identity/cache key.
- The ZipVoice English lexicon also lacked `COVID`; a small tracked supplement
  (`src/sonbook/lexicon-sonbook-en.txt`, `covid || kˈ o ʊ v ɪ d`) is now passed
  to the provider and its SHA-256 is part of the cache identity. This keeps
  “long COVID” as an English phrase instead of reading only “long”.
- Local faster-whisper verification of the new samples: the date sample was
  transcribed as “2025年12月25日…3.5摄氏度” in the standard book. A standalone
  AI sentence sample was recognized as “今天 AI long COVID这样的词…” with a
  detected ~0.27 s gap after “AI”; the standard-book ASR of that English phrase
  varied with the take, so final pronunciation needs ear confirmation. Other
  punctuation marks still have no forced pause.

Backend tests now cover the changed normalization expectations and the
`、` split helper; the standard book was regenerated. The main book was still
paused.
