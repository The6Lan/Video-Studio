# 懒大王视频工作台 · Lazy Sheep Video Studio

> 把一个视频链接，或一篇小红书图文笔记，变成一份**能直接读、能打印、能进知识库**的中文文档。

支持 **B站 / YouTube / 抖音 / 小红书** 四个平台。产物包含 `docx`、`Markdown` 和关键帧图片：
章节导读、可点击目录、关键数字表格、截图/照片、读者讨论附录。

![界面预览](docs/screenshot.png)

---

## 目录

- [它能做什么](#它能做什么)
- [工作流程](#工作流程)
- [快速开始](#快速开始)
- [配置](#配置)
- [支持的平台](#支持的平台)
- [输出长什么样](#输出长什么样)
- [界面说明](#界面说明)
- [架构与目录结构](#架构与目录结构)
- [后端 API](#后端-api)
- [数据存在哪](#数据存在哪)
- [开发与维护](#开发与维护)
- [常见问题](#常见问题)
- [路线图](#路线图)
- [素材声明与许可](#素材声明与许可)

---

## 它能做什么

| 能力 | 说明 |
|---|---|
| 链接 → 文档 | 粘贴链接或拖入本地视频，自动跑完 下载→转写→抽帧→写稿→排版→自查 |
| 精编而非摘要 | 尽量保留原文，只删语气词与重复，不打乱顺序、不改观点 |
| 中英对照 | 英文视频自动生成中英对照；中文视频只出中文 |
| 章节导读 | 每章一句导语；docx 带封面、可点击目录、页码、章节跳转 |
| 关键数字表格 | 文中散落的数字自动整理成对比表 |
| 配图 | 视频按段落运动量抽帧（6 帧拼条 / 单帧）；横图限宽、竖图限高 |
| 评论附录 | 自动筛选评论区里有技术含量的讨论，按内容质量排序而非点赞数 |
| 小红书图文 | OCR 提取图片里的文字做正文，单独抠出照片做插图 |
| 批量队列 | 一次贴多条，串行排队执行 |
| 断点续跑 | 暂停后继续、失败后重试，已完成阶段自动跳过 |
| 成本看板 | 顶栏显示累计篇数、总耗时、模型花费 |
| 开机动画 | 懒羊羊后空翻 3s + 玻璃果冻碰撞 4s，按空格可跳过 |
| 本地运行 | 除模型调用外全部在本机完成，不上传素材 |

---

## 工作流程

```
粘贴链接
   │
   ├─ B站 / YouTube / 抖音 ──► 视频流程
   │     1. 下载（yt-dlp；B站直连，YouTube 走代理+PO Token）
   │     2. 语音转写（本地 whisper.cpp，零成本）
   │     3. 抽帧 + 去重（按画面运动量取样）
   │     4. 写文稿（DeepSeek API，精编/中英对照/切章/表格）
   │     5. 排版（python-docx：封面、目录、页码、图注）
   │     6. 自查（章节数/字数/图数/字体/串台/体积）
   │
   └─ 小红书 ──► 图文流程
         1. feedgrab 抓笔记与评论（需登录态）
         2. 下载图片（带 Referer）→ 转真 JPEG
         3. OCR（macOS Vision）提取图内文字
         4. 抠出照片（白底连通域检测）
         5. 写文章（把 OCR 文本理顺）
         6. 评论筛选 → 附录
         7. 排版 + 自查
   │
   ▼
docx + md + 图片目录  →  可选保存到知识库目录
```

---

## 快速开始

### 方式一：macOS App

```bash
cd app
./build.sh            # 编译 Swift 外壳并组装 .app → ../dist/
open ../dist/懒大王视频工作台.app
```

也可以把生成的 `.app` 拖进 `/Applications`，之后从启动台或 Spotlight 搜索「懒大王」打开。

### 方式二：网页版

```bash
cd studio
python3 server.py
# 打开 http://127.0.0.1:8765
```

后端只用 Python 标准库（`http.server`），没有额外 Web 依赖。

### 依赖清单

| 依赖 | 用途 | 必需 |
|---|---|---|
| Python 3.9+ | 后端、排版 | ✅ |
| `python-docx`、`Pillow` | 文档生成、图片处理 | ✅ |
| `ffmpeg` | 音频提取、抽帧 | 视频流程 |
| `yt-dlp` | 视频下载 | 视频流程 |
| `whisper.cpp`（`whisper-cli`）+ 模型 | 本地语音转写 | 视频流程 |
| `feedgrab`（Python 3.12 venv） | 小红书抓取 | 小红书 |
| `swiftc`（macOS） | OCR 编译、App 构建 | 可选 |

平台相关的坑（代理、PO Token、登录态）见 [`skill/references/platforms.md`](skill/references/platforms.md)，
完整安装步骤见 [`skill/INSTALL.md`](skill/INSTALL.md)。

---

## 配置

工作台调用 DeepSeek API 写文稿。**密钥优先读环境变量**：

| 变量 | 默认 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 无 | 必填（除非本机有 openclaw 配置） |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com/v1` | 接口地址 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 模型名 |
| `VD_PROXY` | `http://127.0.0.1:7897` | YouTube 下载用代理 |
| `STUDIO_PORT` | `8765` | 网页版端口（App 会自动找空闲端口） |

```bash
export DEEPSEEK_API_KEY=sk-xxxx
cd studio && python3 server.py
```

不设置时，会回退读取本机 `~/.openclaw/openclaw.json` 里的 `custom-api-deepseek-com` 配置。

> 密钥只在后端使用，不会进入网页，也不会写进任务记录。

---

## 支持的平台

| 平台 | 状态 | 特别注意 |
|---|---|---|
| B站 | ✅ | 必须直连（`--proxy ""`），走代理会 HTTP 567；无字幕时走本地转写 |
| YouTube | ✅ | 需要代理 + PO Token；下载慢先换节点，别急着换工具 |
| 抖音 | ✅ | 走浏览器取真实视频直链（yt-dlp 的抖音提取器签名不完整） |
| 小红书 | ✅ | 需要登录态；图片是 WebP，必须转 JPEG；文字在图片里，必须 OCR |
| 本地视频 | ✅ | 直接拖进窗口 |

---

## 输出长什么样

docx 结构：

```
封面
目录（书签 + 超链接，点击可跳，无需更新域）
01  章标题
    本章导读：……
    正文段落
    [表格]
    [配图] 图 1
02  ……
读者讨论          ← 评论区精选（可选）
说明              ← 素材来源与处理方式
页脚页码
```

排版规则（跨软件一致）：

- 字体：正文与标题统一 PingFang SC（显式写 `eastAsia`，不依赖主题字体）
- 字号 5 档：封面 22 / 目录 15 / 二级标题 13 / 正文 10.5 / 图注 9
- 每个 run 同时写 `w:sz` 与 `w:szCs`，否则 WPS 与腾讯文档渲染会不一致
- 列表必须写 `w:numPr`，否则 Word 不显示编号

细节见 [`skill/references/format.md`](skill/references/format.md)。

---

## 界面说明

| 区域 | 作用 |
|---|---|
| 左上「输入」 | 粘贴链接（一行一个），自动识别平台并高亮；支持「从剪贴板粘贴」「清空」 |
| 左「最近」 | 历史任务，点击回看；状态点显示 完成/进行/失败 |
| 右上 步骤条 | 四个阶段：下载转写抽帧 / 写文稿 / 排版 / 自查 |
| 右中 日志 | 实时日志，等宽字体；失败标红 |
| 右下 成品 | 「文档」与「Markdown」两个视图，文档视图带真实图片 |
| 底部栏 | 预设目录下拉、保存目录输入、选择文件夹、保存、DOCX/MD 下载 |
| 顶栏 | 累计篇数 / 分钟 / 费用，当前任务状态灯 |

处理中时右下角会显示懒羊羊工位动画（书架、显示器、纸堆），文案随阶段变化。

---

## 架构与目录结构

```
studio/                 工作台本体
  server.py             后端（标准库 HTTP + 任务队列 + 轮询 + SSE）
  index.html            前端（单文件 HTML/CSS/JS，无构建）
  start.sh              网页版启动脚本
  scripts/              引擎
    vd.py               视频：下载 / 转写 / 抽帧 / docx 构建
    article.py          图文：封面 / 目录 / 表格 / 列表 / 图片
    comments.py         评论筛选与回复归属
    crop_images.py      从长图抠照片
    check_doc.py        交付前自查
    ocr.swift           macOS Vision OCR
    layout.swift        文字块坐标
  assets/               背景图、懒羊羊素材
app/                    macOS 外壳
  StudioApp.swift       窗口 + 菜单 + 子进程管理
  build.sh              构建 .app
  icon.icns             图标
skill/                  技能说明（给 AI 助手看的操作手册）
  SKILL.md
  INSTALL.md
  references/           platforms.md、format.md
docs/                   截图
```

技术要点：

- **后端**：单线程队列串行执行任务（避免批量抢 CPU）；任务状态写 JSON，重启后可自动续跑
- **前端**：每 1.2 秒轮询任务详情，`/api/events` SSE 用于文件变更后自动刷新页面
- **持久化**：任务 JSON 存 `~/.local/share/video-to-doc/studio/jobs/`，工作目录存 `.../work/`
- **App**：Swift + WKWebView，启动时找空闲端口、起 Python 子进程、等 `/api/stats` 就绪后加载 `?app=1`

---

## 后端 API

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/jobs` | 提交任务 `{url}`（支持多行） |
| GET | `/api/jobs` | 最近任务列表 |
| GET | `/api/jobs/<id>` | 单个任务详情（实时） |
| POST | `/api/retry` | 从断点续跑 `{id}` |
| POST | `/api/upload` | 上传本地视频（二进制 body，`X-Filename` 头） |
| GET | `/api/preview/<id>` | 成品 Markdown 文本 |
| GET | `/api/asset/<id>/<path>` | 预览用图片 |
| GET | `/api/file/<id>/docx|md` | 下载成品 |
| POST | `/api/save` | 保存到指定目录 `{id, dir}` |
| POST | `/api/pick-dir` | macOS 原生选文件夹（osascript） |
| GET/POST | `/api/presets` | 保存目录预设 |
| GET | `/api/stats` | 累计统计（篇数/分钟/费用/排队数） |
| GET | `/api/version` / `/api/events` | 热更新检查 / SSE 推送 |

---

## 数据存在哪

```
~/Documents/video-digests/            docx / md / 图片目录
~/.local/share/video-to-doc/
  studio/jobs/                        任务记录 JSON
  studio/work/                        任务工作目录（转写、抽帧）
  studio/presets.json                 保存目录预设
  bin/ocr                             OCR 二进制（缺失时自动编译）
```

---

## 开发与维护

- 前端改动热更新：SSE 监听 `index.html`，改文件后页面自动刷新
- 引擎脚本改了要同步到 `studio/scripts/`（App 用包内副本）
- 调开机动画参数：`index.html` 的 `INTRO = { fly: 3000, pop: 4000, stagger: 60 }`，
  撞击幅度在 `jellyPanels()` 的关键帧里
- 新增平台：在 `server.py` 的 `detect_kind()` 加识别，在 `pipeline_*` 加流程

---

## 常见问题

**Q：YouTube 卡在下载？**
A：检查代理是否开启；YouTube 还需要 PO Token 服务（见 `skill/references/platforms.md`）。

**Q：小红书提示需要登录？**
A：登录态存在固定工作目录（`~/.local/share/video-to-doc/xhs-work/sessions/xhs.json`），
过期后在同一个目录里执行 `feedgrab login xhs` 重新扫码。

**Q：文档在 WPS 里字号不一？**
A：python-docx 的 run 如果只写 `w:sz` 不写 `w:szCs`，WPS 会用默认字号渲染。
本项目已统一处理（`apply_size()`），如自己扩展代码请沿用。

**Q：macOS 提示「无法验证开发者」？**
A：本机编译的 App 不受影响；发给别人需要签名/公证。

**Q：任务被中断了怎么办？**
A：点任务列表选中它，底部会显示「从断点重试」；已完成的阶段（下载/转写/抽帧）会自动跳过。

---

## 路线图

- [ ] 文稿内联编辑（预览区直接改，再重新排版）
- [ ] 字幕优先（有 CC 字幕跳过转写）
- [ ] 人工换帧（对某张图不满意可重选时间点）
- [ ] 文档库（搜索、标签、按作者归类）
- [ ] Windows / Linux 支持

---

## 素材声明与许可

界面里的懒羊羊形象来自网络图片，版权归原作者/版权方所有，仅作个人使用。

本项目以 [MIT](LICENSE) 许可发布。
