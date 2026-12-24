# 03: 听到一句：本地 TTS、缓存与点句播放

**What to build:** 在阅读页点任意句子，由本机的 Kokoro v1.1-zh 女声 zf_001 合成并缓存后播放；播放时该句子显示跟读高亮；同一句子再次播放直接使用缓存。合成失败时页面显示明确错误并允许重试。模型在服务启动时加载并预热一次，整本书使用同一个声音；生产路径不调用任何云端 TTS。真实 Kokoro 用样书做手动冒烟。

**Blocked by:** 01（能上传、能读、能重启：第一条竖切）.

**Status:** resolved

- [x] 在阅读页点击某个句子会播放该句子的音频；生产路径使用本地 Kokoro，不把文本发给任何云端服务。
- [x] 播放时该句子被标记为当前跟读高亮。
- [x] 再次播放已生成过的句子使用缓存，不重新合成（可用测试专用 stub 的调用次数验证）。
- [x] 模型只在服务启动时加载/预热一次，不按句子重复加载；整本书使用固定音色。
- [x] 合成失败时页面针对该句子显示明确错误，并提供可用的重试。
- [x] 点击另一个句子时，播放切换到新的句子，不以旧句继续。
- [x] 两个已确认的 seam 使用结果确定的 stub TTS provider 覆盖上述相关行为；真实 Kokoro 的手动冒烟结果作为验收证据。

## Comments

Implemented on `integration/sonbook-v1`. Final verification: 45 pytest tests and 31 Chromium Playwright tests passed; a real Kokoro smoke produced the first chapter start in 1.46s after a warm-up. Code review findings were addressed in the review-fix pass. Known residual limitations are recorded in the final report and README.
