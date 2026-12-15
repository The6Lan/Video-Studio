# 懒大王视频工作台 · Lazy Sheep Video Studio

把一个视频链接或一篇小红书图文笔记，变成一份**能直接读、能打印、能进知识库**的中文文档。

支持 4 个平台：**B站 / YouTube / 抖音 / 小红书**。
产物：`docx` + `Markdown` + 关键帧图片，包含章节导读、关键数字表格、截图/照片、读者讨论附录。

![界面预览](docs/screenshot.png)

---

## 它能做什么

- **链接 → 文档**：粘贴（或拖入）链接，自动完成 下载 → 转写 → 抽帧 → 写文稿 → 排版 → 自查
- **精编而不是总结**：保留原文内容，只删语气词和重复
- **中英对照**：英文视频自动做成中英对照，中文视频只出中文
- **章节导读 + 可点击目录**：docx 自带封面、目录、页码、章节跳转
- **评论附录**：自动筛选评论区里有技术含量的讨论（不是按点赞排）
- **小红书图文**：OCR 提取图片里的文字，单独抠出照片当插图
- **批量队列 / 断点续跑 / 暂停**：长任务可以中断续跑，失败不重来
- **成本看板**：每条任务的耗时与模型花费
- **懒羊羊开机动画**：3s 后空翻 + 4s 果冻撞击，按空格可跳过
- **本地运行**：除模型调用外全部在本机完成，不上传素材

---

## 快速开始

### 方式一：macOS App（推荐，开箱即用）

```bash
cd app && ./build.sh
open ../dist/懒大王视频工作台.app
```

也可以直接把 `.app` 拖进 `/Applications`。

### 方式二：网页版

```bash
cd studio
python3 server.py
# 打开 http://127.0.0.1:8765
```

---

## 配置

工作台调用 DeepSeek API 写文稿。**密钥优先读环境变量**：

```bash
export DEEPSEEK_API_KEY=sk-xxxx
export DEEPSEEK_BASE_URL=https://api.deepseek.com/v1   # 可选
export DEEPSEEK_MODEL=deepseek-chat                    # 可选
```

不设置环境变量时，会尝试读本机 `~/.openclaw/openclaw.json` 里的配置。

> 密钥只在本机后端使用，不会进入网页、不会写进任务记录。

### 其他依赖

| 依赖 | 用途 |
|---|---|
| `python3`（3.9+）+ `python-docx`、`Pillow` | 文档生成与图片处理 |
| `yt-dlp` + `ffmpeg` | 视频下载 |
| `whisper-cli`（whisper.cpp）+ 模型 | 本地语音转写 |
| `feedgrab`（Python 3.12 venv） | 小红书抓取 |
| `swiftc`（macOS） | OCR 编译 / App 构建 |

平台相关的坑（代理、PO Token、登录态等）见 [`skill/references/platforms.md`](skill/references/platforms.md)，完整安装步骤见 [`skill/INSTALL.md`](skill/INSTALL.md)。

---

## 目录结构

```
studio/              工作台本体
  server.py          后端（Python 标准库，零依赖）
  index.html         前端（单文件，无构建）
  start.sh           启动脚本
  scripts/           引擎（下载/转写/排版/评论筛选/自查）
  assets/            背景图与懒羊羊素材
app/                 macOS 原生外壳（Swift + WKWebView）
  StudioApp.swift    窗口 + 后端生命周期
  build.sh           一键打包 .app
skill/               DSH 技能说明（SKILL.md / INSTALL.md / references）
docs/                截图
```

---

## 生成的文件在哪

```
~/Documents/video-digests/            docx / md / 图片目录
~/.local/share/video-to-doc/          任务记录、预设目录、上传缓存
```

---

## 已知限制

- 只支持 macOS（App 外壳与 OCR 依赖 macOS 原生能力）
- 小红书需要登录态（`feedgrab login xhs`），登录态存在固定工作目录
- YouTube 需要代理 + PO Token 服务
- 长视频（30 分钟以上）转写需要几分钟
- 图片里的公式/手写体 OCR 可能出错，文稿里会按原文数据重算

## 素材声明

界面里的懒羊羊形象来自网络图片，版权归原作者/版权方所有，仅作个人使用。

## 许可

MIT
