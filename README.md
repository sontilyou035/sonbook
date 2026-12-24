# Sonbook

只给自己用的本地 EPUB 听书器。当前版本（ticket 02）可以完成真实样书的阅读：章节按原书目录分组，用目录选择任意章节，上一章/下一章切换，正文插图按位置显示，脚注文字保留且脚注链接不跳转，字号和明暗主题可调并在刷新后保持。音频、跟读高亮、进度续听和后台预生成留给后续 ticket。

## 环境

- Python 3.13
- 前端构建和浏览器测试需要 Node 22 与 pnpm（运行服务本身不需要 Node）
- Playwright Chromium（首次运行 E2E 前执行 `pnpm exec playwright install chromium`）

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

默认监听 `0.0.0.0:8000`，启动时会打印本机地址和局域网地址：

- 本机：<http://localhost:8000>
- 同一局域网：`http://<这台 Mac 的局域网 IP>:8000`

服务没有登录或口令，只应在本机/局域网使用，不要把端口映射到公网。按 `Ctrl+C` 停止服务；不会安装开机自启，也不会在停止后留下后台进程。

数据都在仓库根的 `data/` 里（SQLite、每本书的章节 JSON、封面、插图、原始 EPUB）。备份就是拷贝这个目录。`data/` 已被 git 忽略。删除 `data/` 会清空书库。

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SONBOOK_HOST` | `0.0.0.0` | 监听地址 |
| `SONBOOK_PORT` | `8000` | 监听端口 |
| `SONBOOK_DATA_DIR` | `data/` | 数据目录 |
| `SONBOOK_WEB_DIR` | `web/dist` | 托管的前端构建目录 |
| `SONBOOK_LOG_LEVEL` | `info` | uvicorn 日志级别 |
| `SONBOOK_PYTHON` | `.venv/bin/python` | 启动脚本使用的 Python |

## 测试

后端测试（pytest + 真实 HTTP 服务进程 + 每个测试独立的数据目录）：

```bash
.venv/bin/pytest
```

浏览器测试（Playwright 驱动真实后端和真实构建后的前端；每个测试启动独立的数据目录和服务进程）：

```bash
pnpm test:e2e
```

`pnpm test:e2e` 会先构建前端再运行 Playwright。E2E 通过 `Sonbook.command`（即 `./sonbook`）启动真实服务，所以请先完成上面的依赖安装。浏览器测试的 fixture 在 `tests/fixtures/`，用 `tests/fixtures/build_fixtures.py` 重新生成（生成结果已提交）。其中 `toc-grouped.epub` 覆盖目录分组，`illustrated.epub` 覆盖插图和脚注；后端测试还会用仓库根的样书《疗愈的饮食与断食.epub》验证真实目录、插图和脚注。

## 当前内容模型

- 书 → 章节 → 段落 → 句子，句子在服务端切分一次并落盘。
- 句子 ID 形如 `{bookId}:{chapterOrdinal}:{sentenceOrdinal}`，句序号在一章内从 0 开始；章节序号从 0 开始。
- 每个句子带 `startOffset`/`endOffset`，相对所属段落的 `text`。
- 章节按 EPUB 自己的目录（NCX）分组：目录的一项是一章，标题段之间的 spine 文档归入前面那一章；标题取自目录；第一个目录项之前的文档（如只含封面的 titlepage）不成为章节。没有可用目录时回退为每个 spine 文档一章；EPUB 3 的 nav 目录尚未支持。
- 章节 JSON 存在 `data/books/<bookId>/chapters/<ordinal>.json`，SQLite 只存索引和状态。章节同时带 `paragraphs`（段落与句子）和 `blocks`（按阅读顺序排列的段落/插图引用）；插图引用在落盘时指向 `data/books/<bookId>/images/` 里的文件，API 返回 `/api/books/{bookId}/images/{name}`。
- 插图按内容哈希命名并去重；`alt` 取自 EPUB。正文中的行内插图会把所在文字块在插图位置分成前后两段，以保持阅读顺序。
- 脚注链接只保留链接里的文字（如 `[1]`）和脚注段落文字；阅读页把它们渲染成普通文字，不生成可跳转的链接。
- 书导入后不可变；重复上传按源文件 SHA-256 去重；损坏或不支持的文件返回明确错误，已导入的书不受影响。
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
  app.py                # create_app：数据目录、后台导入 worker、静态前端托管
  api.py                # /api 路由与上传/书库/章节/插图接口
  store.py              # SQLite 索引与状态
  importer.py           # 后台导入线程：解析 EPUB、写章节 JSON、插图和封面
  epub.py               # EPUB 校验与解析、NCX 目录分组、段落与插图提取
  sentences.py          # 句子边界规则
  models.py             # 句子/段落/章节与段落块/插图块模型
tests/                  # 后端测试（真实服务进程）和 EPUB fixtures
web/                    # React + TypeScript + Vite 前端
e2e/                    # Playwright 浏览器测试
playwright.config.ts
```

## API

- `GET /api/health`
- `POST /api/books`（multipart，字段名 `file`）：新书返回 201 + 状态 `importing`；重复返回 200 + 已有书；不支持的文件 415；损坏的文件 400
- `GET /api/books`
- `GET /api/books/{id}`
- `GET /api/books/{id}/cover`
- `GET /api/books/{id}/images/{name}`
- `GET /api/books/{id}/chapters`
- `GET /api/books/{id}/chapters/{ordinal}`

导入在后台线程完成，`GET /api/books/{id}` 的 `status` 从 `importing` 变为 `ready`，失败时变为 `failed` 并带 `error`。`GET /api/books/{id}/chapters` 是按目录排列的章节列表（即目录）；章节接口返回段落、句子和按顺序混排段落/插图的 `blocks`，供后续 ticket 的跟读高亮、点句播放和续听使用。
