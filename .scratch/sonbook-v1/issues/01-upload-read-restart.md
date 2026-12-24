# 01: 能上传、能读、能重启：第一条竖切

**What to build:** 一个只给自己用的本地网页听书器的第一条竖切：手动启动后，我能从这台 Mac 或同一局域网内的浏览器打开网页（不需要登录），上传一本 EPUB，在书库中看到封面和书名，打开书读到章节标题和段落（一次一章、纵向滚动）。同一本 EPUB 重复上传不会产生第二个条目，损坏或不支持的文件会显示明确错误；书、章节和句子内容在服务重启后仍然存在。目录导航、插图与脚注、阅读偏好和全部音频能力留给后续 ticket。

**Blocked by:** None (can start immediately).

**Status:** resolved

- [x] 一条命令或双击脚本能手动启动服务；网页可从本机与局域网地址打开，不需要登录或口令。
- [x] 上传有效的 EPUB 后，书库显示它的封面和书名；可以存入多本书。
- [x] 打开一本书能看到章节页：章节标题和段落，一次显示一章，章内纵向滚动。
- [x] 服务端返回的章节内容按段落和句子组织；句子是后续跟读高亮和续听的单位。
- [x] 重复上传同一本 EPUB 不会新增第二个书库条目。
- [x] 上传损坏或不支持的文件时，页面给出明确错误，书库不被破坏。
- [x] 导入/解析进行中有清晰的准备状态，完成后书进入可读状态。
- [x] 停止并重启服务后，已导入的书和章节内容仍然存在。
- [x] 服务不会安装开机自启；停止服务后不留下后台进程。
- [x] 已确认的两个测试 seam（HTTP API 与浏览器 E2E）覆盖上传、书库和阅读这条竖切，并针对真实运行的应用。

## Comments

Implemented on `integration/sonbook-v1`. Final verification: 45 pytest tests and 31 Chromium Playwright tests passed; a real Kokoro smoke produced the first chapter start in 1.46s after a warm-up. Code review findings were addressed in the review-fix pass. Known residual limitations are recorded in the final report and README.
