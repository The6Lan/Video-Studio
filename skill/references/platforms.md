# 平台坑位与解法（全部实测）

## B站

- **必须直连**：走代理下载会 `HTTP 567`（CDN 拒绝海外 IP）。元信息接口却能正常返回，所以"能取标题"不等于"能下流"。
- yt-dlp 参数：`--proxy ""`
- 无 CC 字幕 → 必须本地 whisper 转写。

## YouTube

- 现在大量视频强制 **SABR 流**，所有格式都是 m3u8，且分片需要 **PO Token**。
- 三个条件缺一不可：
  1. yt-dlp ≥ 2026.10（旧版调插件会报 `debug() got an unexpected keyword argument 'once'`）
  2. `--js-runtimes node`（解 YouTube 的 JS 挑战）
  3. 本地 bgutil POT 服务（`127.0.0.1:4416`）
- 有 cookie 时**不要**再加 `--extractor-args youtube:player_client=android`（会报 "Requested format is not available"）。
- **速度主要看节点**：同一视频，日本节点 ~1MB/分钟级，香港节点 ~30MB/30 秒。下载慢先换节点，别急着换工具。
- 换节点方法（CokeCloud / mihomo）：
  ```bash
  # 查延迟并切换 GLOBAL
  curl -s "http://127.0.0.1:39797/proxies" | python3 -m json.tool | head
  # PUT /proxies/GLOBAL {"name":"🇭🇰 香港01[直连]"}
  ```

## 抖音

- yt-dlp 的 Douyin 提取器**源码里签名算法是 TODO**，走不通（报 "Fresh cookies are needed"）。
- 可行路径：Playwright 打开视频页 → 从 `<video>` 标签读真实直链 → curl 流式下载。
  ```bash
  # 关键点
  # 1) 页面 URL 要转成 https://www.douyin.com/video/<id>
  # 2) curl 带 Referer: https://www.douyin.com/
  # 3) 不要用 node 缓冲整个文件（500MB 会撑爆内存），导出 URL 交给 curl
  ```
- 兜底：让用户自己下载 mp4 给本地路径（100% 可用）。

## 小红书

- 必须登录态；`feedgrab login xhs` 一次扫码。
- **登录态跟着工作目录走**（默认 `sessions/`），换目录要带 `FEEDGRAB_DATA_DIR`。
- `OUTPUT_DIR` 不设就不会落盘，只在终端打印。
- 图片是 **WebP**（文件名伪装成 .jpg），python-docx 不认 → 必须用 PIL 转真 JPEG。
- 图片有防盗链 → 下载必须带 `Referer: https://www.xiaohongshu.com/`。
- 图文笔记的正文往往只有一句"看图👇"，**文字全在做图片里** → 必须 OCR。
- 评论：`XHS_FETCH_COMMENTS=true`；回复者可能是楼主也可能是网友，标注前要跟 frontmatter 的 author 比对。

## 通用

- 图片压不动就先缩尺寸（最长边 1200px），再谈质量；docx 目标 < 5MB。
- 纯文字页不要硬插长图（会出现两套排版），用表格/列表/导读提密度。
