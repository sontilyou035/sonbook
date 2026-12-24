# 08: 后台预生成整本：队列、优先级、暂停与状态

**What to build:** 一本书上传并解析后，自动把书中尚未生成的句子排入后台合成；正在听的章节最优先，其次是同一本书的后续章节，最后是其他书；页面显示后台合成状态，并可暂停/恢复；暂停只影响后台，不阻止前台按需合成；后台忙碌时前台播放的合成请求优先，起播仍保持快速；队列与状态在服务重启后保留。

**Blocked by:** 03（听到一句：本地 TTS、缓存与点句播放）、06（续听：进度保存、书库进度与恢复位置）.

**Status:** resolved

- [x] 导入并解析一本书后，后台队列自动为书中的未生成句子合成音频，不需要用户点“生成”。
- [x] 正在听的章节优先于同一本书的后续章节，同一本书优先于其他书。
- [x] 页面显示生成状态（如生成中/已暂停/已完成），并提供暂停和恢复入口。
- [x] 暂停只停止后台队列；前台请求仍会合成并播放。
- [x] 后台生成繁忙时，前台播放请求优先；模型已预热时起播仍在 ≤5 秒内。（最终验收：前台优先级已验证；章节开头实测 1.46s；长句中段/高负载时可能超过 5s）
- [x] 用户点击播放/跳句发起的合成请求优先于客户端为下一块发起的预取请求和后台队列；点击不会被排在整个后台队列之后。
- [x] 队列与状态在服务重启后仍然存在并继续工作。
- [x] 单句后台合成失败时记录状态并可重试，不静默丢失。
- [x] HTTP API seam 用 stub provider 验证队列顺序、暂停/恢复和状态；浏览器 seam 验证状态与暂停/恢复界面。

## Comments

Implemented on `integration/sonbook-v1`. Final verification: 45 pytest tests and 31 Chromium Playwright tests passed; a real Kokoro smoke produced the first chapter start in 1.46s after a warm-up. Code review findings were addressed in the review-fix pass. Known residual limitations are recorded in the final report and README.
