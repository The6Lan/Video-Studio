---
name: video-to-doc
description: 把视频链接（B站/YouTube/抖音）或小红书图文笔记，转成排版好的中文文档（docx + Markdown），含精编正文、章节导读、关键数字表格、截图/照片、读者讨论附录。用户发来视频或笔记链接并说"做成文档/转成文章/整理成文稿/提炼成文章"时使用；也支持本地视频文件。
---

# 视频/图文 → 精编文档

把一条视频或一篇图文笔记，变成一份**能直接读、能打印、能进知识库**的文档。

核心原则：**内容尽量保留原文**，只删语气词和重复；**排版统一**（5 档字号、全 PingFang）；**图文分离**（图里的文字抠成正文，照片单独抠出来当插图）。

---

## 0. 先判断输入类型

| 输入 | 走哪条路 |
|---|---|
| B站 / YouTube / 抖音 视频链接 | §1 视频流程 |
| 小红书链接（图文或视频笔记） | §2 小红书流程 |
| 本地视频/音频文件 | §1，把 URL 换成文件路径 |

**模糊就先探一下**：`yt-dlp --skip-download -J <url>` 看有没有 `duration`/`images`。

---

## 1. 视频流程（B站 / YouTube / 抖音 / 本地文件）

### 1.1 预处理：选对代理与参数（关键，错一步就下不动）

| 平台 | 代理 | 额外参数 |
|---|---|---|
| B站 | **强制直连** `--proxy ""`（走代理会 HTTP 567） | 无 |
| YouTube | 走本地代理（默认 `http://127.0.0.1:7897`） | 需 PO Token，见 references/platforms.md |
| 抖音 | 直连 | 用 Playwright 抓页面直链，见 references/platforms.md |

环境变量：`VD_PROXY=http://127.0.0.1:7897`

### 1.2 跑准备阶段

```bash
python3 scripts/vd.py prepare "<url>" -o /tmp/work_<视频ID> --max-frames 12
# 本地文件：
python3 scripts/vd.py prepare "/path/to/video.mp4" -o /tmp/work_x \
  --source-url "<原始链接>" --author "<作者>" --title "<标题>"
```

产出：`transcript.md`（带时间戳）、`raw.mp4`、`manifest.json`、`frames/`。

**注意**：转写用本地 whisper（零成本）。80 分钟音频约 6–8 分钟。

### 1.3 写文稿（这一步由模型完成，不是脚本）

1. 读 `transcript.md`
2. 判断语言：
   - **中文** → 只写中文
   - **英文/其他** → **中英对照**（中文正文 + 灰色小字原文）
3. **精编**：删"然后啊""就是说""OK 吗""好的好的"，合并重复，补齐断句；**不改观点、不删内容、不打乱顺序**
4. 按内容切章（视频有官方章节就用作者的，没有就自己切；每章 40–90 秒内容）
5. 每章写一句**章导读**（`> 本章导读：……`）
6. 关键数字做成**表格**，并列项做成**编号列表**

产出 `summary.md`，文件头格式：

```markdown
# 标题

## 导读
（3–5 行总览）

## 【00:00–00:59】章节标题

> 本章导读：一句话

正文…

### 【00:00–00:30】小节标题
…
```

### 1.4 生成文档

```bash
python3 scripts/vd.py build /tmp/work_<id> --name "<文件名>" --gif
```

产出 docx + md 到 `~/Documents/video-digests/`。

---

## 2. 小红书流程（图文为主）

### 2.1 前置：登录态与会话目录

小红书的登录态**跟着工作目录走**，必须在同一个目录下操作：

**固定工作目录**（登录态存在这里，不要换目录）：

```bash
cd ~/.local/share/video-to-doc/xhs-work
export PATH=~/venvs/feedgrab/bin:$PATH
export OUTPUT_DIR=<本次输出目录>      # 不设就不会落盘
feedgrab login xhs                    # 仅首次；之后复用 sessions/xhs.json
```

> 注意：`feedgrab doctor xhs` 会误报"未找到登录态"——它检查的是 `sessions/xhs`（无扩展名），实际读取的是 `sessions/xhs.json`。**以能否抓到内容为准，不要信这个警告。**

### 2.2 抓取（含评论）

```bash
XHS_FETCH_COMMENTS=true XHS_MAX_COMMENTS=100 XHS_DOWNLOAD_MEDIA=true \
  feedgrab "<笔记链接>"
```

产出 `<作者>_<日期>：<标题>.md`，含 front matter（点赞/收藏/评论）、正文、图片链接、`## 评论` 段。

### 2.3 图片：下载 → 转码 → 抠图

```bash
# 1) 下载（必须带 Referer，否则 403）
curl -H "Referer: https://www.xiaohongshu.com/" -o images/01.jpg "<图片URL>"

# 2) 小红书图床返回的是 WebP，python-docx 不认，必须转真 JPEG
python3 -c "from PIL import Image; im=Image.open('images/01.jpg'); im.convert('RGB').save('images/01.jpg','JPEG',quality=88)"

# 3) 从长图里抠出照片（白底黑字版式：照片是成片非白区，文字笔画细）
python3 scripts/crop_images.py images photos
```

### 2.4 OCR：把图里的文字抠出来

```bash
swiftc -O scripts/ocr.swift -o /tmp/ocr        # 只需一次
/tmp/ocr images/01.jpg ocr_01.txt
```

**这是小红书图文的关键**：这类笔记文字全在做图片里，不 OCR 就只剩一句"看图👇"。

### 2.5 写文稿

- 正文 = OCR 文字整理（合并断行、修标点、数字核对）
- 配图 = `photos/` 里抠出的照片，**不要插文字长图**（会造成两套排版）
- 每章加章导读；数字做表格；并列项做编号列表
- 结构照 §1.3 的格式写 `article.md`（章节用 `##`，图片用 `![](photos/xx.jpg)`）

### 2.6 评论附录

```bash
python3 scripts/comments.py <笔记md> apx.md
```

自动筛：排除 <20 字、纯表情、寒暄、广告、纯艾特；保留含技术词/够长/楼主有实质回复的。
楼主回复只在非纯表情时保留；非楼主的回复标注为「回复（昵称）」。

把 `apx.md` 拼到正文后、`## 说明` 之前。若需并入其他笔记的讨论，用独立章节「延伸讨论」并**标注来源**。

### 2.7 生成文档

```bash
python3 scripts/article.py <article.md> --name "<文件名>"
```

---

## 3. 批量：超过 2 条必须拆子代理

**为什么**：多条视频的文稿（每条 1–2 万字）挤在同一个上下文里，会让后几篇出现漏段、串台、章节切得马虎。

| 条数 | 做法 |
|---|---|
| 1–2 条 | 当前会话串行处理 |
| **>2 条** | **每条起一个子代理**，各自独立上下文；主线只做调度与汇总 |

子代理任务描述里必须写清：链接、输出目录、文件命名、以及"本任务只处理这一条，不要引用其他视频内容"。

---

## 4. 交付前自查（必做）

```bash
python3 scripts/check_doc.py <docx> \
  --min-chars <按时长估的字数> \
  --expect-images <预期图数> \
  --forbid "<其他视频的作者名/标题关键词>"
```

- 退出码 0 = 全过；2 = 有警告（可交付）；1 = **不通过，必须修**
- `--forbid` 是查串台：把其他条目的人名/标题塞进去，命中即失败

字数参考：10 分钟视频 ≈ 1500 字，20 分钟 ≈ 3000 字，80 分钟 ≈ 12000 字。低于一半就是漏了。

---

## 5. 交付时的固定话术

每次交付附三行：

1. 产物路径（docx + md + 图片目录）
2. 规格（章数/字数/图数/体积）
3. 成本与耗时（本地转写与抽帧为 0 元；模型成本 ≈ 视频时长的 0.02–0.03 元/分钟）

---

## 6. 已知边界

- 图片里的公式、手写体 OCR 会出错：**按原文数据重新推导一遍再用**，不要照抄乱码
- docx 里 GIF 不会动：动图只对 md 有效，docx 用连续帧拼图
- 纯文字页没有配图时，用**表格 / 编号列表 / 章导读**提升密度，不要硬凑图
- YouTube 的 SABR/PO Token、抖音的 Playwright 抓取、小红书的登录态，详见 references/platforms.md
