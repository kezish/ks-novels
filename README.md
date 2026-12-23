# ks-novels

Independent, self-maintained novel downloader: a Go download engine, a
FastAPI job queue and a mobile-friendly browser UI. Initial support is for
52书库 with independent UTF-8 TXT downloads. Project language: Chinese.

## Repository map

| Directory | Owner | Purpose |
| --- | --- | --- |
| `scraper/` | Go | Full YuriScraper v0.7.0-derived download engine, site adapters, TXT/EPUB converter, command line and tests |
| `server/` | Python | FastAPI session auth, SQLite queue, worker, progress, retention, attachments |
| `web/` | HTML/CSS/JS | Responsive browser UI, progress polling and device-local TXT downloads |
| `tests/` | Python | API, authentication, URL safety and TXT attachment integration tests |
| `.github/workflows/` | CI | Go and Python regression tests |

## Features

- Paste 1–30 52书库 book-homepage URLs, one per line; pending queue limit 100.
- Persistent SQLite worker: download one book at a time (4 chapter workers,
  2 requests/s), retry/cancel tasks, temporary server files kept for 12 h.
- TXT preserves all front matter before chapter 1, including the synopsis,
  mini-theater, genre/tags and author's intention. The original chapter reader
  still strips duplicated intro from body content.
- Each book is delivered as an individual TXT attachment to the requesting
  browser device. No ZIP files. On desktop Chrome and supported Android Chrome,
  the submit button immediately asks for one destination folder and then
  automatically saves each completed TXT to that folder. Keep the tab open;
  an existing file is never overwritten (a numbered suffix is added).
  Browsers without File System Access directory support, including iPhone
  Chrome, keep per-book TXT download links. A manual queue-only button and
  save-completed-files recovery action remain available.
- One password-protected user: persistent server-side sessions over HTTPS in production.

## Local development

Use Go 1.26.5+ and Python 3.11+.

```bash
(cd scraper && CGO_ENABLED=0 go test -short ./...)
python -m venv .venv
. .venv/bin/activate
pip install -e .
python -m unittest discover -s tests -v
node --test tests/test_browser_logic.cjs  # Node.js 22+, front-end flow tests
```

To run the application, create a private password file with a 24+ character
password and provide a working Go CLI:

```bash
(cd scraper && CGO_ENABLED=0 go build -o ../yuri-scraper ./cmd/yuri_scraper)
export NOVELS_PASSWORD_FILE=/path/to/private/password-file
export NOVELS_DATA_DIR=/tmp/ks-novels-dev
export NOVELS_YURI_BIN="$PWD/yuri-scraper"
export NOVELS_ORIGIN=http://127.0.0.1:18765
uvicorn app:app --app-dir server --host 127.0.0.1 --port 18765
```

The login username for the existing private deployment is `ks`.
Localhost HTTP is for local testing only; public deployment uses Caddy HTTPS.
No user secrets, downloaded books, SQLite state, or runtime caches are tracked.

## Source and attribution

The scraper was initially copied from
[Eurekaimer/yuri_scraper](https://github.com/Eurekaimer/yuri_scraper) at
commit `4771d7ef22ee1c2116beecccc9636f9d222e798c` (v0.7.0), with the
existing tested full-introduction TXT patch incorporated directly into the
source. Go module/import paths have been relocated to
`github.com/kezish/ks-novels/scraper`. The original README and source
headers were preserved. See [scraper/UPSTREAM.md](scraper/UPSTREAM.md)
for provenance and the upstream project's MIT license declaration.

This repository is developed independently; periodic upstream merging is
not required. Keep attribution intact when modifying the derived source.

## NixOS deployment

`kezish/nixos-config` owns deployment concerns only: fixed-source Nix
fetching, Go build, Python runtime, the systemd sandbox, SOPS credentials,
Caddy TLS and instance settings. It pins a specific `ks-novels` commit
and verifies its source hash; it does not automatically deploy new pushes.
It retains the original YuriScraper module for compatibility/rollback.

The live application uses `/var/lib/novels-web` for the SQLite queue and
transient book files, and receives `NOVELS_YURI_BIN`, `YURI_SCRAPER_CONFIG`,
`NOVELS_DATA_DIR`, and `NOVELS_ORIGIN` from systemd. Updating application
source must preserve that state directory.

Release path: test/commit here → update pinned commit/hash in
`nixos-config` → Nix eval/build → remote `nixos-rebuild test` → verify
Caddy and NaiveProxy → merge → `nixos-rebuild switch`.

## 每日新书（多书源）

访问 /daily 查看每日书单，展开简介后下载。久久原站下载页在点击时解析
download_1 原生 TXT 链接并直接跳转，不要求预置登录 Cookie。52书库通过既有
Go 队列按需生成单本 TXT，完成后保存或手动点击保存。原批量下载入口保持不变。

- 久久：女生大类最新上传与只看新书两个榜单。
- 52：言情栏目（含部分无CP）；第一阅读页仅提取第一章前的完整简介。
- 爱下电子书（ixdzs.tw）：通过网站的 `sitemap/newbooks.xml` 获取最近入库作品（避免把章节更新当作新书）。每日书单仅采集「現代言情」「古代言情」且没有明确 GL/BL/无CP 标签的 BG 作品；已排除书籍记录在 `source_rejections`，防止每小时重新请求；旧版本收录的非 BG 来源在下一次同步时清理，不影响其他书源关联的书籍。
- 爱下电子书搜索：使用原站 `/bsearch` 列表。搜索列表没有可靠性向字段；选择性向筛选时按需读取每本详情页的原站分类与标签，最多 3 个并发并缓存结果；未选择性向时直接返回列表，展开简介时补齐标签。明确支持 BG、耽美、百合、无CP、同人筛选；原站没有可靠男频标记，暂不参与男频筛选。无法确认的作品留作未知，筛选结果中跳过。
- 爱下电子书下载：使用原站 ZIP 入口，服务端解压并将 GB18030/Big5/UTF-8 TXT 统一转成 UTF-8，再经既有队列返回独立 TXT。
- SQLite catalog.sqlite3 独立于 jobs.sqlite3；按书源ID及书名/作者标准化去重，
  保留来源，保守模糊匹配并记录疑似重复。
- 采集窗口初始七天，成功后保留48小时重叠；失败不推进水位；每日书单按
  首次发现时间发布，已发布作品不会因新增来源重复列入。
- 通知模块保留普通每日书单的 `NotificationProvider` 与 outbox；新增「面向ks推荐」独立通知 outbox 与 Bark 适配器（`server/notifications/bark.py`），按 `book_id` 幂等，每本最多在第一次进入日报时推送一次，失败保留待发送并在下一轮同步重试。仅在 NixOS 通过 `NOVELS_BARK_URL` 和 systemd `CREDENTIALS_DIRECTORY/bark-device` 配置后启用，Bark 设备凭据不存放于应用仓库。

运行（生产环境仅由 nixos-config 声明的 systemd timer 调度，默认每小时采集、08:00 UTC+8 发布；以下命令供开发测试）：

    NOVELS_DATA_DIR=/var/lib/novels-web PYTHONPATH=server python -m catalog.cli sync
    NOVELS_DATA_DIR=/var/lib/novels-web PYTHONPATH=server python -m catalog.cli daily

新增书源实现 server/sources/base.py 的 SourceAdapter 并注册于 registry.py。
原生下载及现有52队列下载已支持，其他生成型下载器需增加对应下载包装；爱下电子书的下载包装位于 `server/sources/ixdzs_download.py`。


生产环境的服务、定时任务及部署配置统一维护于 kezish/nixos-config。应用只提供一次性采集与发布 CLI，不包含独立的调度器。

## 登录会话

使用原有账号和密码登录，浏览器保存 HttpOnly、SameSite=Lax 的持久化 Cookie（HTTPS 下额外启用 Secure 和 __Host- 前缀）。会话哈希存于 sessions.sqlite3；不记录明文会话令牌。服务重启及更新保留会话，退出登录撤销当前会话，主密码变更在服务重启后撤销旧会话。登录失败限制按客户端 IP 和全局计数，认证策略由 nixos-config 管理。HTTP Basic Auth 已取消；API 调用也使用会话。生产环境的登录参数：NOVELS_SESSION_MAX_DAYS、NOVELS_SESSION_IDLE_DAYS、NOVELS_LOGIN_MAX_FAILURES、NOVELS_LOGIN_WINDOW_SECONDS。

每日书单顶部提供实时同步进度，读取受会话保护的 /api/catalog/sync-status；显示各书源阶段、当前页真实计数、累计入库及错误。原站不提供筛选日期范围内的准确总数，阶段进度不等同于小说总量百分比。当前已运行的旧版本采集器通过 CLI 文件锁和数据库统计显示活动及入库数；下一轮起记录完整进度。系统定时任务及其触发方式仍全部由 nixos-config 管理。


### 面向ks推荐（固定专题）

- 规则的唯一事实来源：`server/catalog/recommendations.py`；按「哨向 / 星际 / ABO」三个主题分组，结合小说原始简介、书名及 BG/GB 类型线索判定，明确排除 BL/GL/无CP；一般性的「精神力」「帝国」不单独触发。
- 新书同时保留原始分类，并通过 SQLite `recommendation_matches` 记录推荐主题；`recommendation_policy` 记录规则版本用于旧书补索引，`recommendation_outbox` 保留逐书通知送达状态。下一次调整规则需提升 `RULE_VERSION`。
- 「面向ks推荐」在每日新书筛选中始终固定显示；点击 Bark 通知跳转至对应日期并自动选择该专题。已有其他分类的小说不会被复制成第二本书。
- Bark: 通过 CN2 现有自建实例 loopback POST `/push`，使用 `NOVELS_BARK_URL=http://127.0.0.1:18881` 与 systemd runtime credential `bark-device`；成功响应必须 `code=200`。Bark 不可用时进程非零退出并保留 outbox，避免静默丢通知；不触发全站普通新书通知。

### 爱下电子书繁简转换

解压 ZIP 并解码 GB18030/Big5/UTF-8 后，使用 NixOS 注入的 `NOVELS_OPENCC_BIN`（OpenCC CLI）以 `tw2sp.json` 完成台湾繁体到大陆简体的词组级转换，再编码 UTF-8 TXT。文件名也做相同转换。缺少 OpenCC 时任务明确失败、可重试；不静默输出繁体文件。
