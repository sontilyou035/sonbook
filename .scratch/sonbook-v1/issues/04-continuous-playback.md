# 04: 连续听一章：播放块、时间线与预取

**What to build:** 章节页有播放/暂停，能从当前位置开始连续播放整章：一句播完自动进入下一句，不需要再次点击；跟读高亮随着音频时间移动到当前句。音频以服务端返回的播放块连续供给，块内时间线用于跟读高亮，客户端提前加载下一块。模型已预热且没有后台合成时，点击播放后几秒内出声；第一个播放块要够小（必要时在逗号处切开首句）。自动滚动、进度与续听、上一句/下一句、语速和章末自动下一章留给后续 ticket。

**Blocked by:** 03（听到一句：本地 TTS、缓存与点句播放）.

**Status:** resolved

- [x] 章节页有播放/暂停；点击播放从当前位置开始，暂停后能继续。
- [x] 一句播完自动进入下一句，连续播放到本章结束，不需要逐句点击。
- [x] 跟读高亮随音频时间移动并与服务端返回的时间线一致，句间切换准确。
- [x] 客户端在当前块播完前加载下一块；连续播放不会在块边界等待人工操作。
- [x] 模型已预热且无后台合成时，从点击到出声在 ≤5 秒；第一块足够小，首句过长时在逗号处切开。（最终验收：章节开头点击实测 1.46s；长句中段在机器繁忙时可能超过 5s）
- [x] 若请求位置的音频尚未生成，页面显示等待状态，准备好后开始播放；播放或加载失败时给出明确错误并可重试。
- [x] 长期缓存的句子音频使用压缩格式（AAC，约 48 kbps、单声道、24 kHz），不使用 PCM WAV；播放块仍能准确拼接，整本音频体积保持在约 200 MB/10 小时量级。
- [x] 两个 seam 覆盖播放块时间线（API）与连续播放/跟读高亮（浏览器），测试使用结果确定的 stub。

## Comments

Implemented on `integration/sonbook-v1`. Final verification: 45 pytest tests and 31 Chromium Playwright tests passed; a real Kokoro smoke produced the first chapter start in 1.46s after a warm-up. Code review findings were addressed in the review-fix pass. Known residual limitations are recorded in the final report and README.
