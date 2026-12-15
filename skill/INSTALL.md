# 依赖安装

本机（macOS Apple Silicon）已装好下列全部依赖，换机器时照此安装。

## 必需

```bash
# 1) 视频下载与解析
brew install yt-dlp ffmpeg        # 或 pip3 install --user -U yt-dlp

# 2) 文档生成
pip3 install python-docx pillow numpy

# 3) 本地语音转写（whisper.cpp）
brew install whisper-cpp
# 模型放到 ~/.local/share/whisper-models/
#   ggml-large-v3-turbo.bin  (1.5G，中文/英文效果最好)
#   ggml-silero-v5.1.2.bin   (864K，VAD 用，可选)
# 下载源：https://hf-mirror.com/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
```

## 小红书图文（feedgrab）

```bash
# 独立 venv（feedgrab 需要 Python ≥3.10，系统 3.9 不行）
curl -LsSf https://astral.sh/uv/install.sh | sh
~/.local/bin/uv venv ~/venvs/feedgrab --python 3.12
~/.local/bin/uv pip install --python ~/venvs/feedgrab/bin/python3 \
  "feedgrab[all] @ git+https://github.com/iBigQiang/feedgrab.git"

# 首次登录（必须在固定工作目录下执行，登录态跟着目录走）
cd <固定工作目录> && ~/venvs/feedgrab/bin/feedgrab login xhs
```

## 抖音

```bash
# Playwright（抓页面内视频直链，不依赖签名算法）
npx --yes playwright@1.48.0 install chromium
```

## YouTube（PO Token）

三个条件缺一不可：

```bash
# 1) 新版 yt-dlp（必须 ≥2026.10，旧版不支持新接口）
~/.local/bin/uv pip install --python ~/venvs/feedgrab/bin/python3 -U "yt-dlp[default]"

# 2) bgutil POT 服务（生成 PO Token）
git clone --depth 1 https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git /tmp/bgutil
cd /tmp/bgutil/server && npm install && npx tsc
node build/main.js --port 4416 --host 127.0.0.1 &

# 3) 调用时带 node 运行时
~/venvs/feedgrab/bin/yt-dlp --js-runtimes node --cookies-from-browser chrome ...
```

## OCR（macOS 原生，无需安装）

```bash
swiftc -O scripts/ocr.swift -o /tmp/ocr          # 编译一次
/tmp/ocr <图片> [输出txt]
```

## 代理

国内网络下 YouTube 必须走代理；B站/抖音必须直连（走代理会 567 或被风控）。

```bash
export VD_PROXY=http://127.0.0.1:7897      # 只对 YouTube 生效
```
