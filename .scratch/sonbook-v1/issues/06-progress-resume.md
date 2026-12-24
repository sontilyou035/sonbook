# 06: 续听：进度保存、书库进度与恢复位置

**What to build:** 听书位置自动保存为章节、句子和句子内毫秒；书库显示每本书的进度；重新打开书时停在保存的章节、句子和句内位置，显示播放按钮而不自动出声；刷新页面、关闭重开或重启服务后仍能续听。

**Blocked by:** 04（连续听一章：播放块、时间线与预取）.

**Status:** resolved

- [x] 播放时进度自动保存，不用手动保存；保存内容包含章节、句子和句内毫秒。
- [x] 书库显示每本书的进度。
- [x] 重新打开一本书停在保存的章节和句子，页面显示播放按钮，不会自动播放。
- [x] 点击播放后从保存的句子和句内位置继续，而不是从章首重新开始。
- [x] 刷新页面、关闭重开以及重启服务后，进度仍存在并可用。
- [x] 多本书的进度互不干扰。
- [x] 相关测试覆盖进度持久化（API）与恢复、不自动播放（浏览器）。

## Comments

Implemented on `integration/sonbook-v1`. Final verification: 45 pytest tests and 31 Chromium Playwright tests passed; a real Kokoro smoke produced the first chapter start in 1.46s after a warm-up. Code review findings were addressed in the review-fix pass. Known residual limitations are recorded in the final report and README.
