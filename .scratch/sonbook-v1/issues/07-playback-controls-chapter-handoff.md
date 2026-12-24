# 07: 播放控制与章节衔接：上一句/下一句、语速、章末自动下一章

**What to build:** 播放器提供上一句/下一句控制；语速可在 0.75–2.0 间调整，调速时跟读高亮仍与音频一致；播放中到达章节结尾时自动进入下一章继续播放，最后一章结束时停止。语速选择在刷新后保留。

**Blocked by:** 04（连续听一章：播放块、时间线与预取）.

**Status:** resolved

- [x] 上一句/下一句控制把播放移动到相邻句子并保持跟读高亮一致。
- [x] 语速可在 0.75–2.0 间调整；播放中改变语速时跟读高亮仍准确。
- [x] 语速选择在刷新页面后保留。
- [x] 章节在播放中结束时，自动进入下一章并继续播放；最后一章结束时停止。
- [x] 手动暂停时不触发自动下一章；只有播放到章末才自动衔接。
- [x] 相关行为在浏览器 seam 有测试；章节结束判断由 API 行为支撑。

## Comments

Implemented on `integration/sonbook-v1`. Final verification: 45 pytest tests and 31 Chromium Playwright tests passed; a real Kokoro smoke produced the first chapter start in 1.46s after a warm-up. Code review findings were addressed in the review-fix pass. Known residual limitations are recorded in the final report and README.
