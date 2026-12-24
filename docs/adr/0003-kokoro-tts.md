# 朗读引擎用 Kokoro v1.1-zh 女声 zf_001

v1 固定使用 sherpa-onnx 的 `kokoro-multi-lang-v1_1` 模型、`zf_001`（sid 3）音色，前台实例 4 线程；后台预生成另用同一模型的 2 线程实例，见 [ADR-0004](./0004-foreground-background-tts-instances.md)。它是本地样音试听后的选择：中文音色多，优先听感而非速度；MeloTTS 更快但只有一个音色，系统 `say` 质量明显更低，云 TTS 因隐私被排除。代价是这台 Intel Mac 上每 10 小时音频重新合成约需 3.7 小时，换引擎或音色会触发重新生成，因此引擎被包在 provider 接口里。
