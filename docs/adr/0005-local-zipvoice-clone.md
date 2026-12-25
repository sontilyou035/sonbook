# 本地 ZipVoice 零样本克隆作为可选 TTS provider

使用者希望在保持全本地、个人使用的前提下，得到接近蔡钰本人音色的朗读。Kokoro 的 103 个说话人无法克隆新的音色，MOSS-TTS-Nano 又因当前 Intel Mac / Python 3.13 无法安装其 torch 依赖，所以先选 ZipVoice：

- 模型：ZipVoice-Distill 的 FP32 encoder/decoder（未量化的 `fm_decoder.onnx` / `text_encoder.onnx`），24 kHz Vocos vocoder。
- 参考：`data/voice_refs/caiyu/reference.wav`（约 10 s）和 `reference.txt`；参考是使用者提供、仅限本机个人使用的素材。
- 接入：新增 `ZipVoiceTtsProvider`，通过 `data/tts.json` 的 `provider: "zipvoice"` 选择；没有该配置时仍用 Kokoro。前台 4 线程、后台 2 线程各加载一份模型。
- 缓存：voice 身份包含参考音频/文本的 SHA-256、FP32 精度、速度和步数；换参考或模型会自动重新合成。Kokoro 的发音覆盖词典不适用于 ZipVoice。
- 当前参数：速度 1.0（使用者试听后选择），4 steps；句间仍沿用现有 150 ms 拼接。

代价是生成本机很慢（实测标准段落 RTF 约 3–4）、FP32 模型约 550 MB 且两份实例内存更高；FP32 的金属质感已被使用者听感验收（比 int8 轻），但还没有按标点做停顿。先只生成标准试听书，主书后台继续暂停；是否恢复整本预生成另行确认。以后若 MOSS-TTS-Nano 等 48 kHz CPU 克隆方案可运行，可再新增 provider 比较，不必改变缓存/队列接口。
