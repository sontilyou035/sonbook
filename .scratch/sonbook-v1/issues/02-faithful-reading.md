# 02: 真实样书完整阅读：目录、章节切换、插图、脚注与阅读偏好

**What to build:** 用真实样书完成完整阅读：章节按书的目录正确分组，目录可以打开并选择任意章节；用上一章/下一章切换；正文插图显示；脚注文字按原文显示、脚注链接不跳转；字号和明暗主题可调，并在刷新后保持。这个 ticket 只处理阅读体验，不含音频。

**Blocked by:** 01（能上传、能读、能重启：第一条竖切）.

**Status:** resolved

- [x] 样书里的章节按原书目录分组，而不是每个 HTML 文件一章。
- [x] 阅读页有目录，选择某一章会打开那一章。
- [x] 上一章/下一章按钮能正确切换章节：首章没有上一章，末章没有下一章。
- [x] 正文中的插图在正确位置显示，不破坏文字排版。
- [x] 脚注文字仍显示在正文中；点击脚注链接不会跳转或打开外部页面。
- [x] 字号可调，刷新页面后仍是所选字号。
- [x] 明暗主题可切换，刷新页面后仍是所选主题。
- [x] 可在两个 seam 上观察的行为有对应测试：目录与章节切换用浏览器测试；插图引用与脚注文本通过 API 或浏览器测试验证。

## Comments

Implemented on `integration/sonbook-v1`. Final verification: 45 pytest tests and 31 Chromium Playwright tests passed; a real Kokoro smoke produced the first chapter start in 1.46s after a warm-up. Code review findings were addressed in the review-fix pass. Known residual limitations are recorded in the final report and README.
