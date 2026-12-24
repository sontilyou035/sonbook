# 05: 自动跟随：自动滚动与「回到朗读处」

**What to build:** 朗读时，如果当前句子离开阅读区，页面自动滚动并把它带到舒适的位置；手动滚动页面会暂停自动跟随，页面出现「回到朗读处」；点击后回到当前朗读的句子并恢复跟随。

**Blocked by:** 04（连续听一章：播放块、时间线与预取）.

**Status:** resolved

- [x] 当跟读高亮移动到当前视口之外时，页面自动滚动，使当前句子可见并停在舒适位置。
- [x] 当前句仍在阅读区时，页面不做多余的跳动。
- [x] 用户手动滚动时自动跟随暂停，页面不会把用户拉回朗读位置。
- [x] 手动滚动后页面显示「回到朗读处」；点击它滚动到当前句子并恢复自动跟随。
- [x] 浏览器 seam 的测试覆盖自动滚动、手动暂停与返回朗读位置。

## Comments

Implemented on `integration/sonbook-v1`. Final verification: 45 pytest tests and 31 Chromium Playwright tests passed; a real Kokoro smoke produced the first chapter start in 1.46s after a warm-up. Code review findings were addressed in the review-fix pass. Known residual limitations are recorded in the final report and README.
