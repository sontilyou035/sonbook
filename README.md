# Sonbook

只给自己用的本地 EPUB 听书器。当前版本（ticket 02 + 03 + 04 + 05 + 06 + 07 + 08）可以完成真实样书的连续听读：章节按原书目录分组，用目录选择任意章节，上一章/下一章切换，正文插图按位置显示，脚注文字保留且脚注链接不跳转，字号和明暗主题可调并在刷新后保持；阅读页显示当前章节与句子进度（第几章/共几章、第几句/共几句）；在阅读页点任意句子会用本机 TTS 合成并缓存（当前配置为 ZipVoice 声线克隆，可用 `data/tts.json` 切回 Kokoro），从该句开始连续播放整章，跟读高亮按服务端返回的时间线随音频移动，当前句离开阅读区时页面自动滚动到舒适位置，手动滚动会暂停自动跟随并显示「回到朗读处」；阅读控制集中在贴近正文栏的右侧浮动工具栏，包含播放/暂停、目录、上一章/下一章、字号/主题和 0.75–2.0 语速（语速选择刷新后保留），客户端提前加载下一播放块；播放块中相邻分段之间有固定的 150ms 静音，块时长和时间线都包含这段静音；章节播到结尾自动进入下一章继续播放，最后一章播完停止，手动暂停不会触发自动衔接；句子音频以无损 WAV 缓存，合成失败时显示句子级错误并可重试。听书位置自动保存为章节、句子和句内毫秒，书库显示每本书的进度；重新打开书时停在保存的章节和句子且不自动播放，点播放从保存的句内位置续听（把句内偏移发给服务端裁剪音频，不靠浏览器 seek）。上传并解析一本书后，后台会自动排队合成整本尚未生成的句子：当前查看或正在听的章节最优先，其次是同一本书的后续章节和前面的章节，最后是其他书；阅读页打开章节会上报当前查看章节提示，但不会改动听书进度；书库和阅读页显示后台生成状态（生成中/已暂停/已完成，失败会显示数量和最近错误）并可暂停/恢复。暂停只停止后台队列，前台点句/播放仍会按需合成；用户点击和跳句优先于客户端下一块预取和后台队列，预取又优先于后台队列。队列、暂停状态和失败重试时间保存在服务端，重启后继续。

## 环境

- Python 3.13
- 前端构建和浏览器测试需要 Node 22 与 pnpm（运行服务本身不需要 Node）
- Playwright Chromium（首次运行 E2E 前执行 `pnpm exec playwright install chromium`）
- 本地 Kokoro 模型 `kokoro-multi-lang-v1_1`（约 601 MB，不入库；见下面“本地朗读模型”）
- `ffmpeg`（用于把无损分段拼成播放块；需要能在 `PATH` 中找到，或用 `SONBOOK_FFMPEG` 指定）

## 安装依赖

在仓库根目录执行：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
pnpm install
pnpm --dir web build
```

前两步是运行服务的依赖；`pnpm install` 和 `pnpm --dir web build` 用来构建前端。前端构建产物由后端托管，运行时不再依赖 Node。

## 启动

两种方式启动的是同一个服务：

```bash
./sonbook
```

或在 Finder 里双击 `Sonbook.command`。

默认监听 `0.0.0.0:8000`，启动时会加载并预热本地 Kokoro 模型（开启后台预生成时还会加载一份 2 线程的后台实例），然后打印本机地址和局域网地址：

- 本机：<http://localhost:8000>
- 同一局域网：`http://<这台 Mac 的局域网 IP>:8000`

服务没有登录或口令，只应在本机/局域网使用，不要把端口映射到公网。按 `Ctrl+C` 停止服务；不会安装开机自启，也不会在停止后留下后台进程。

数据都在仓库根的 `data/` 里（SQLite、每本书的章节 JSON、封面、插图、原始 EPUB、模型和音频缓存）。备份就是拷贝这个目录。`data/` 已被 git 忽略。删除 `data/` 会清空书库和已生成的音频。

### 本地朗读模型

朗读使用本机的 Kokoro v1.1-zh 模型（女声 `zf_001`，sid 3，开启日期/数字/电话规则 FST）。前台朗读用 4 线程；后台预生成用同一个模型、音色和参数的第二个实例（2 线程），这样后台合成不会让用户点击排在后面，也减少对前台 CPU 的争用（决策与代价见 `docs/adr/0004-foreground-background-tts-instances.md`）。线程数不进入缓存键，音频质量不变；代价是启动时多加载并预热一份模型、多占一份内存，后台吞吐也低于前台。模型不随仓库分发，默认从数据目录的 `data/models/kokoro-multi-lang-v1_1` 加载，也可以用 `SONBOOK_TTS_MODEL_DIR` 指定任意目录，例如直接指向 bench 下载的模型：

```bash
SONBOOK_TTS_MODEL_DIR="$PWD/bench/models/kokoro-multi-lang-v1_1" ./sonbook
```

模型目录至少需要 `model.onnx`、`voices.bin`、`tokens.txt`、`lexicon-us-en.txt`、`lexicon-zh.txt` 和 `date-zh.fst`、`number-zh.fst`、`phone-zh.fst`。模型缺失或损坏时服务会在启动阶段直接失败并打印缺少的路径和文件，不会悄悄退回云端或改用其它引擎。

### 后台预生成

- 上传并解析完成后，服务端自动把书中尚未合成的句子排入后台队列，不需要点“生成”。章节首句过长时按播放用的同一规则在逗号处切成两段，两段都排队；已经合成过的句子（按缓存键判断）不会重复合成。
- 队列顺序按当前查看/收听状态动态计算：阅读页打开章节时写入当前查看章节（独立于听书进度），优先处理这个章节，然后是该书后续章节，再是该书前面的章节，最后是其他书（其他书按最近活动、再按最近上传排序）。如果没有查看提示就按保存的听书进度；打开章节或保存新进度（用户跳章）后会立即重新排序。
- 暂停/恢复按书生效，暂停状态写入 SQLite；暂停只阻止后台队列继续取句子，正在合成的那一句会做完再停。前台点句、跳句和续听不检查暂停状态，仍会按需合成并播放。
- 前台播放和后台预生成各用一份本地 TTS 实例并共享音频缓存：前台请求不会等待后台正在合成的句子，后台也排在用户点击之后；同一缓存键用进程内锁去重，避免两个实例重复合成或同时写同一个音频文件。前台内部仍按优先级排队：用户点句/跳句（`priority=user`）> 客户端下一块预取（`priority=prefetch`）；后台固定使用 `background` 优先级，并限制为 2 线程以减少 CPU 争用。
- 后台失败会记录在 `segments` 里，按 1s、2s、4s…最多 60s 的间隔自动重试；失败期间队列继续处理其他句子，`GET .../generation` 会返回失败数量与最近错误。前台再次请求该句也会立即重试。
- 预生成状态由章节内容加 `segments` 状态推导，暂停状态在 `generation_state` 表，失败重试时间在 `segments.next_retry_at`；重启后队列、暂停和重试都会继续。

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SONBOOK_HOST` | `0.0.0.0` | 监听地址 |
| `SONBOOK_PORT` | `8000` | 监听端口 |
| `SONBOOK_DATA_DIR` | `data/` | 数据目录 |
| `SONBOOK_WEB_DIR` | `web/dist` | 托管的前端构建目录 |
| `SONBOOK_LOG_LEVEL` | `info` | uvicorn 日志级别 |
| `SONBOOK_PYTHON` | `.venv/bin/python` | 启动脚本使用的 Python |
| `SONBOOK_TTS_MODEL_DIR` | `<数据目录>/models/kokoro-multi-lang-v1_1` | 本地 Kokoro 模型目录 |
| `SONBOOK_TTS_PROVIDER` | `kokoro` | 朗读 provider；生产用 `kokoro`，自动测试用 `stub` |
| `SONBOOK_BACKGROUND_GENERATION` | `on` | 后台预生成开关；`off` 只用于测试前台合成路径，此时生成状态显示为已暂停 |
| `SONBOOK_FFMPEG` | `ffmpeg` | 用于音频压缩和播放块拼接的 ffmpeg 可执行文件 |

## 测试

后端测试（pytest + 真实 HTTP 服务进程 + 每个测试独立的数据目录；测试自动使用确定时长的 stub TTS provider，不需要真实模型）：

```bash
.venv/bin/pytest
```

浏览器测试（Playwright 驱动真实后端和真实构建后的前端；每个测试启动独立的数据目录和服务进程）：

```bash
pnpm test:e2e
```

`pnpm test:e2e` 会先构建前端再运行 Playwright。E2E 通过 `Sonbook.command`（即 `./sonbook`）启动真实服务，所以请先完成上面的依赖安装。浏览器测试按真实自动播放策略运行（不关闭自动播放限制），覆盖上传/书库、目录与翻章、插图/脚注、字号/主题/语速、点句合成与缓存、失败重试、连续播放与下一块预取、跟读高亮与自动滚动、进度续听、章节/句子进度显示，以及后台生成状态、暂停/恢复和查看章节优先级等 UI 行为。E2E 同样自动配置 stub TTS：固定 2 秒音频，并让“然后离开了。”这一句第一次合成失败，用来覆盖错误提示和重试；只测前台合成路径的旧测试用 `SONBOOK_BACKGROUND_GENERATION=off` 与后台队列隔离。测试 stub 还支持 `SONBOOK_STUB_TTS_DELAY_MS`（每次合成前等待，用来观察暂停与优先级）和 `SONBOOK_STUB_TTS_FAIL_TIMES`（同一句前 N 次合成失败，用来验证失败重试）。后台队列、优先级、暂停、重启持久化和失败重试由 `tests/test_generation.py` 与 `e2e/background-generation.spec.ts` 覆盖。浏览器测试的 fixture 在 `tests/fixtures/`，用 `tests/fixtures/build_fixtures.py` 重新生成（生成结果已提交）。其中 `toc-grouped.epub` 覆盖目录分组，`illustrated.epub` 覆盖插图和脚注，`footnote-sup.epub` 覆盖裸数字上标脚注，`auto-scroll.epub` 覆盖自动滚动、手动暂停与回到朗读处；后端测试还会用仓库根的样书《疗愈的饮食与断食.epub》验证真实目录、插图和脚注。Chromium 是自动化浏览器基准；Safari 上的关键流程仍需在 v1 验收时手动确认（Playwright WebKit 只能作为代理辅助，不能代替真实 Safari）。

真实 Kokoro 不进自动测试，用样书手动冒烟：

```bash
SONBOOK_TTS_MODEL_DIR="$PWD/bench/models/kokoro-multi-lang-v1_1" ./sonbook
```

打开 <http://localhost:8000>，上传样书《疗愈的饮食与断食》，上传完成后书库会显示后台生成状态，整本未生成的句子会自动排队合成；打开一章后点章节页的“播放”或任意句子，第一句应在几秒内出声，跟读高亮随音频自动移动到下一句，整章不需要逐句点击，再次播放已合成的句子应直接复用缓存。后台生成期间仍可点“暂停生成”/“恢复生成”，暂停时点句播放不受影响。

## 当前内容模型

- 书 → 章节 → 段落 → 句子，句子在服务端切分一次并落盘。
- 句子 ID 形如 `{bookId}:{chapterOrdinal}:{sentenceOrdinal}`，句序号在一章内从 0 开始；章节序号从 0 开始。
- 每个句子带 `startOffset`/`endOffset`，相对所属段落的 `text`。
- 章节按 EPUB 自己的目录（NCX）分组：目录的一项是一章，标题段之间的 spine 文档归入前面那一章；标题取自目录；第一个目录项之前的文档（如只含封面的 titlepage）不成为章节。没有可用目录时回退为每个 spine 文档一章；EPUB 3 的 nav 目录尚未支持。
- 章节 JSON 存在 `data/books/<bookId>/chapters/<ordinal>.json`，SQLite 只存索引和状态。章节同时带 `paragraphs`（段落与句子）和 `blocks`（按阅读顺序排列的段落/插图引用）；插图引用在落盘时指向 `data/books/<bookId>/images/` 里的文件，API 返回 `/api/books/{bookId}/images/{name}`。
- 插图按内容哈希命名并去重；`alt` 取自 EPUB。正文中的行内插图会把所在文字块在插图位置分成前后两段，以保持阅读顺序。
- 脚注链接只保留链接里的文字（如 `[1]`）和脚注段落文字；裸数字 `<sup>n</sup>` 在导入时转成 `[n]`。阅读页把它们渲染成普通文字，不生成可跳转的链接；脚注编号只显示，不送进 TTS。非数字上标（如 `<sup>注</sup>`）没有可依赖的编号语义，仍会作为正文送进 TTS，属于已知限制。
- 书导入后不可变；重复上传按源文件 SHA-256 去重；损坏或不支持的文件返回明确错误，已导入的书不受影响。
- 句子音频按缓存键（引擎、模型、音色、合成参数、音频编码参数和规整后的文本）落在 `data/audio/<哈希前两位>/<哈希>.wav`，缓存记录在 SQLite 的 `segments` 表；音频是 24 kHz 单声道 16-bit PCM WAV（无损），旧版本留下的 AAC/WAV 缓存不会命中新缓存键，会按需重新生成。
- 播放块按需由若干已缓存分段无损拼成，相邻分段之间插入固定 150ms 静音；块文件按内容哈希落在 `data/blocks/<哈希前两位>/<哈希>.wav`（可安全清理，下次请求会重建），块时长和块内时间线由拼接时的分段时长与静音直接累加得出；单段的第一个小块直接返回该段缓存文件，不重复拼接。
- 每个播放请求的第一块刻意做小：只返回目标句（章节首句过长时在第一个逗号处切成两个仍属于同一句的小段，第一块只给前半段）；客户端随后用 `maxMs` 请求连续的后续块。
- 生产路径只调用本机 TTS（Kokoro 或 ZipVoice）；仓库里没有任何云端 TTS 调用。
- 后台预生成不单独保存任务表：待生成队列由章节内容与 `segments` 状态推导；暂停在 `generation_state`，当前查看章节提示在 `view_state`（不覆盖 `progress`），失败重试时间在 `segments.next_retry_at`。
- ticket 01 导入的旧书没有按目录重新分组；它们仍按当时的 spine 文档显示章节。重新导入同一文件会按哈希去重，不会自动迁移；需要新分组时请删除对应数据后重新上传。

## 目录结构

```text
sonbook                 # 一条命令启动服务
Sonbook.command         # 可双击的启动脚本，调用 ./sonbook
requirements.txt        # 运行依赖
requirements-dev.txt    # 运行 + 测试依赖
pytest.ini
src/sonbook/
  __main__.py           # 启动 uvicorn，读取环境变量
  app.py                # create_app：数据目录、后台导入/预生成 worker、静态前端托管
  api.py                # /api 路由与上传/书库/章节/插图接口
  store.py              # SQLite 索引与状态
  importer.py           # 后台导入线程：解析 EPUB、写章节 JSON、插图和封面
  epub.py               # EPUB 校验与解析、NCX 目录分组、段落与插图提取
  sentences.py          # 句子边界规则
  content.py            # 共享的章节句子展开与长句切分 planner
  models.py             # 句子/段落/章节与段落块/插图块模型
  playback.py           # 播放块时间线、下一游标、150ms 静音与块拼装
  tts.py                # provider 接口、文本规整、分段缓存与 TtsService
  generation.py         # 后台预生成队列、优先级、暂停/恢复与失败重试
  tts_providers.py      # 本地 Kokoro / ZipVoice provider 和确定性的测试 stub
  audio.py              # WAV 采样与播放块无损拼接
tests/                  # 后端测试（真实服务进程）和 EPUB fixtures
web/                    # React + TypeScript + Vite 前端
e2e/                    # Playwright 浏览器测试
playwright.config.ts
```

## API

- `GET /api/health`
- `POST /api/books`（multipart，字段名 `file`）：新书返回 201 + 状态 `importing`；重复返回 200 + 已有书；不支持的文件 415；损坏的文件 400
- `GET /api/books`
- `GET /api/books/{id}`：书库和单本书信息包含 `progress`（章节、句子、句内毫秒、更新时间；未开始听时位置字段为 null）
- `GET /api/books/{id}/cover`
- `GET /api/books/{id}/images/{name}`
- `GET /api/books/{id}/chapters`
- `GET /api/books/{id}/chapters/{ordinal}`
- `GET /api/books/{id}/chapters/{ordinal}/animation`：返回该章预置的 HTML 动画（`text/html`）；没有则 404。动画文件位于 `data/animations/<bookId>/<chapterOrdinal>.html`，阅读页通过沙箱 iframe 展示
- `GET /api/books/{id}/chapters/{ordinal}/playback?from={sentenceOrdinal}&maxMs={n}&offsetMs={n}&priority={user|prefetch|background}`：按需合成（或复用缓存）播放块并返回 `audioUrl`、块内 `timeline`（`sentenceOrdinal`、块内 `startMs`/`endMs`，相邻分段之间有 150ms 静音）、`next`（`sentenceOrdinal` + 句内 `offsetMs`）、`chapterEnd` 和 `nextChapterOrdinal`。省略 `maxMs` 时只返回第一小块（目标句，或章节首句在逗号处切开后的第一段）；传 `maxMs` 时从该位置起按句打包连续分段，直到下一句会超过 `maxMs` 为止（至少包含目标句，静音计入 `maxMs`）。`offsetMs` 用于从同一句的句内位置继续（例如长句切开后的后半段），由服务端裁剪已听部分，默认 0。`priority` 决定需要合成时的排队优先级，默认 `user`（用户点句/跳句）；客户端下一块预取使用 `prefetch`，后台队列内部使用 `background`。
- `GET /api/books/{id}/progress`：读取保存的听书位置，返回章节、句子、句内毫秒、章节标题和更新时间
- `PUT /api/books/{id}/progress`：保存 `{chapterOrdinal, sentenceOrdinal, offsetMs}`；书、章或句不存在时返回 404，非法数值返回 422
- `PUT /api/books/{id}/view`：保存 `{chapterOrdinal}` 作为当前查看章节提示，只影响后台生成优先级，不修改听书进度；书或章不存在时返回 404，非法数值返回 422
- `GET /api/books/{id}/generation`：后台预生成状态：`status` 为 `generating`/`paused`/`completed`，以及 `paused`、`total`、`generated`、`failed`、`pending`（按句子计数，句首长句的两段都缓存后才算已生成）和 `lastError`；书还在导入或导入失败时返回 409
- `POST /api/books/{id}/generation/pause`、`POST /api/books/{id}/generation/resume`：暂停/恢复这本书的后台队列并返回最新生成状态；暂停只影响后台，不影响前台按需合成
- `GET /api/audio/{cacheKey}`：返回缓存的分段无损 WAV 音频（`audio/wav`），带长期缓存头
- `GET /api/blocks/{blockKey}`：返回按需拼好的无损 WAV 播放块（`audio/wav`），带长期缓存头

导入在后台线程完成，`GET /api/books/{id}` 的 `status` 从 `importing` 变为 `ready`，失败时变为 `failed` 并带 `error`。`GET /api/books/{id}/chapters` 是按目录排列的章节列表（即目录）；章节接口返回段落、句子和按顺序混排段落/插图的 `blocks`，供跟读高亮、点句播放和续听使用。导入完成后后台预生成自动开始。
