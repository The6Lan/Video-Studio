#!/usr/bin/env python3
"""
vd.py — 视频链接 → 文案 + 关键帧截图 → 文档（MVP: B站）

子命令：
  prepare <url> [-o 工作目录]     下载视频、解析文字稿、抽帧去重，产出 manifest
  build   <工作目录> [--md 报告.md] 把 summary.md 渲染成 docx + markdown

依赖：yt-dlp / ffmpeg / python-docx / Pillow / numpy
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

CUE_EP = "https://mcp.cuecue.cn/api/omni-reader/mcp/"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"

# 代理：海外平台走代理，国内平台强制直连（B站 CDN 对海外 IP 返回 567）
PROXY = os.environ.get("VD_PROXY", "http://127.0.0.1:7897")
OVERSEAS = ("youtube.com", "youtu.be", "ytimg.com")


def proxy_args(url):
    if any(h in url for h in OVERSEAS):
        return ["--proxy", PROXY] if PROXY else []
    return ["--proxy", ""]


def extra_args(url):
    """YouTube 现在常触发机器人校验，优先带浏览器 cookie"""
    if any(h in url for h in OVERSEAS):
        ck = os.environ.get("VD_YT_COOKIES", "chrome")
        if ck:                     # 有 cookie 时用默认 web 客户端（android+cookie 会报格式不可用）
            return ["--cookies-from-browser", ck]
        return ["--extractor-args", "youtube:player_client=android"]
    return []



# ---------------------------------------------------------------- 基础工具
def run(cmd, timeout=1800, check=True):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError(f"命令失败: {' '.join(cmd[:3])}...\n{p.stderr[-800:]}")
    return p


def log(msg):
    print(msg, flush=True)


def cue_key():
    p = Path.home() / ".cue/config.json"
    if not p.exists():
        sys.exit("缺少 ~/.cue/config.json（Cue API Key）")
    return json.loads(p.read_text())["api_key"]


# ---------------------------------------------------------------- L0 链接归一
def normalize_url(url):
    url = url.strip()
    # 本地文件（抖音下载兜底路径）
    p = Path(url[7:] if url.startswith("file://") else url).expanduser()
    if p.exists() and p.is_file():
        return "LOCAL", str(p.resolve())
    if re.search(r"youtu\.?be|youtube\.com", url):
        m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", url)
        if not m:
            sys.exit(f"无法识别 YouTube 视频 ID: {url}")
        vid = m.group(1)
        return vid, f"https://www.youtube.com/watch?v={vid}"
    if re.search(r"b23\.tv|bili2233\.cn", url):
        p = run(["curl", "-sSI", "-m", "15", "-A", UA, url], check=False)
        loc = ""
        for line in p.stdout.splitlines():
            if line.lower().startswith("location:"):
                loc = line.split(":", 1)[1].strip()
        if not loc:
            sys.exit(f"短链还原失败: {url}")
        url = loc
    m = re.search(r"(BV[0-9A-Za-z]{10})", url)
    if not m:
        sys.exit(f"无法从链接中识别 BV 号: {url}")
    bv = m.group(1)
    pm = re.search(r"[?&]p=(\d+)", url)
    norm = f"https://www.bilibili.com/video/{bv}/"
    if pm:
        norm += f"?p={pm.group(1)}"
    return bv, norm


def get_meta(url):
    if Path(url).exists():
        dur = duration_of(Path(url))
        return {"title": Path(url).stem, "duration": dur, "uploader": "本地文件",
                "upload_date": "", "webpage_url": str(url), "thumbnail": ""}
    p = run(["yt-dlp", "--skip-download", "--no-warnings", "-J"] + proxy_args(url) +
            extra_args(url) + ["--socket-timeout", "20", url], timeout=180)
    d = json.loads(p.stdout)
    return {
        "title": d.get("title") or "未命名",
        "duration": d.get("duration") or 0,
        "uploader": d.get("uploader") or "",
        "upload_date": d.get("upload_date") or "",
        "webpage_url": d.get("webpage_url") or url,
        "thumbnail": d.get("thumbnail") or "",
    }


# ---------------------------------------------------------------- L1 视频
def download(url, out_mp4):
    if Path(url).exists():
        if out_mp4.exists():
            out_mp4.unlink()
        try:
            os.link(url, out_mp4)          # 同盘硬链接，不占双份空间
        except Exception:
            import shutil
            shutil.copy2(url, out_mp4)
        return
    run(["yt-dlp", "-f", "bv*[height<=720]+ba/b[height<=720]/b"] + proxy_args(url) +
        extra_args(url) +
        ["--merge-output-format", "mp4", "--no-warnings", "--retries", "5",
         "--socket-timeout", "30", "-o", str(out_mp4), url], timeout=3600)


# ---------------------------------------------------------------- L2 文字稿
def cue_call(name, args, timeout=70):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": args}}).encode()
    p = run(["curl", "-sS", "--max-time", str(timeout), "-X", "POST", CUE_EP,
             "-H", f"Authorization: Bearer {cue_key()}",
             "-H", "Content-Type: application/json",
             "-H", "Accept: application/json, text/event-stream",
             "--data-binary", body], timeout=timeout + 10, check=False)
    for line in p.stdout.splitlines():
        line = line.strip()
        if line.startswith("data: "):
            line = line[6:]
        if line.startswith("{"):
            r = json.loads(line)
            if "result" in r:
                txt = "".join(c.get("text", "") for c in r["result"].get("content", []))
                try:
                    return json.loads(txt)
                except Exception:
                    return {"_raw": txt}
            raise RuntimeError(json.dumps(r.get("error", "unknown"), ensure_ascii=False))
    raise RuntimeError("Cue 无响应: " + (p.stdout[:200] or p.stderr[:200]))


def cue_transcript(url, cache):
    if cache.exists():
        return cache.read_text()
    st = cue_call("parse", {"source": url, "detail": "text"})
    op = st.get("operation_id")
    if not op:
        raise RuntimeError(f"parse 未返回 operation_id: {st}")
    log(f"  已提交解析: {op}")
    deadline = time.time() + 1200
    while st.get("status") == "processing" and time.time() < deadline:
        time.sleep(min(st.get("poll_after_seconds") or 10, 15))
        try:
            st = cue_call("get_parse_status", {"operation_id": op, "wait_ms": 20000})
        except Exception as e:
            log(f"  轮询抖动，稍后重试: {e}")
            time.sleep(5)
            continue
        log(f"  状态: {st.get('status')}")
    if st.get("status") != "completed":
        raise RuntimeError(f"解析未完成: status={st.get('status')} "
                           f"code={st.get('code')} msg={st.get('message')}")
    r = st.get("result")
    text = r if isinstance(r, str) else (r or {}).get("text") or st.get("text") or ""
    if not text.strip():
        raise RuntimeError("解析完成但内容为空")
    cache.write_text(text)
    return text


MODEL_DIR = Path.home() / ".local/share/whisper-models"
MODEL_PREF = ["ggml-large-v3-turbo.bin", "ggml-medium.bin", "ggml-small.bin"]


def pick_model():
    for name in MODEL_PREF:
        p = MODEL_DIR / name
        if p.exists() and p.stat().st_size > 50e6:
            return p
    sys.exit(f"找不到可用的 whisper 模型（{MODEL_DIR} 下的 {'/'.join(MODEL_PREF)}）")


def _merge_segments(segs, min_chars=10, max_chars=32):
    """把 whisper 的碎段合并成语义句，保留起始时间"""
    out, buf, start = [], "", None
    for s in segs:
        txt = (s.get("text") or "").strip()
        if not txt:
            continue
        t0 = s.get("offsets", {}).get("from", 0) / 1000
        if start is None:
            start = t0
        buf += txt
        if len(buf) >= min_chars and (re.search(r"[。！？!?]$", buf) or len(buf) >= max_chars):
            out.append((start, buf))
            buf, start = "", None
    if buf:
        out.append((start or 0, buf))
    return out


def local_asr(mp4, workdir, model=None):
    """本地 whisper.cpp 转写，零成本"""
    model = model or pick_model()
    wav = workdir / "audio.wav"
    if not wav.exists():
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(mp4),
             "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
    prefix = workdir / "asr"
    pr = run(["whisper-cli", "-m", str(model), "-f", str(wav), "-l", "auto",
              "-t", "8", "-oj", "-of", str(prefix)], timeout=3600)
    lang = None
    m = re.search(r"auto-detected language:\s*([a-zA-Z]{2,3})", pr.stderr or "")
    if m:
        lang = m.group(1).lower()
    jf = Path(str(prefix) + ".json")
    if not jf.exists():
        raise RuntimeError("whisper-cli 未产出 JSON")
    d = json.loads(jf.read_text())
    segs = d.get("transcription") or d.get("segments") or []
    merged = _merge_segments(segs)
    lines = []
    for t, txt in merged:
        lines.append(f"[说话人1 {int(t)//60:02d}:{int(t)%60:02d}] {txt}")
    text = "\n".join(lines)
    if lang is None:      # 兜底：按字符占比判断
        cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        lang = "zh" if cjk > len(text) * 0.15 else "en"
    (workdir / "transcript.md").write_text(text)
    return text, model.name, lang


TS = r"(\d{1,2}):(\d{2})(?::(\d{2}))?"


def to_sec(h, m, s=None):
    if s is None:
        return int(h) * 60 + int(m)
    return int(h) * 3600 + int(m) * 60 + int(s)


def parse_transcript(text):
    """把 [画面 mm:ss] / [说话人N mm:ss] 抽成带时间的条目"""
    items = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"\[(画面|说话人\s*\d+)\s+" + TS + r"\]\s*(.*)", line)
        if m:
            kind = "screen" if m.group(1) == "画面" else "speech"
            items.append({"t": to_sec(m.group(2), m.group(3), m.group(4)),
                          "kind": kind, "text": m.group(5).strip()})
        else:
            items.append({"t": None, "kind": "plain", "text": line})
    return items


def text_at(items, t, kinds=("speech", "screen")):
    """取 t 之前最近的一条（或最近 12 秒内）"""
    best = None
    for it in items:
        if it["t"] is None or it["kind"] not in kinds:
            continue
        if it["t"] <= t:
            best = it
    return best


# ---------------------------------------------------------------- L3 关键帧
def scene_times(video, threshold=0.3):
    p = run(["ffmpeg", "-hide_banner", "-i", str(video),
             "-filter:v", f"select='gt(scene,{threshold})',showinfo",
             "-f", "null", "-"], check=False, timeout=1800)
    return [float(x) for x in re.findall(r"pts_time:([0-9.]+)", p.stderr)]


def duration_of(video):
    p = run(["ffmpeg", "-hide_banner", "-i", str(video)], check=False)
    m = re.search(r"Duration: (\d+):(\d{2}):(\d{2})", p.stderr)
    if not m:
        return 0.0
    return to_sec(m.group(1), m.group(2), m.group(3))


def grab(video, t, path):
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}",
         "-i", str(video), "-frames:v", "1", "-q:v", "2", "-y", str(path)])


def dhash(path, size=8):
    from PIL import Image
    im = Image.open(path).convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(im.getdata())
    bits = 0
    for r in range(size):
        for c in range(size):
            bits = (bits << 1) | (px[r * (size + 1) + c] < px[r * (size + 1) + c + 1])
    return bits


def hamming(a, b):
    return bin(a ^ b).count("1")


def flatness(path):
    """画面信息量：接近纯色/黑屏的帧要丢掉"""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(path).convert("L").resize((64, 36)), dtype=float)
    return float(a.std())


def _sig(path, size=(96, 54)):
    """画面指纹：96x54 灰度，对文字/翻页敏感，对压缩噪声不敏感"""
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(path).convert("L").resize(size), dtype=np.float32)


def pick_frames(video, outdir, max_frames=12, min_gap=2.0):
    import numpy as np

    dur = duration_of(video)
    step = 2.0 if dur <= 300 else (4.0 if dur <= 1200 else 8.0)
    cand = [round(i * step, 2) for i in range(1, int(dur // step) + 1)]
    cand = [t for t in cand if 2.0 < t < dur - 2.0]
    cand += [t for t in scene_times(video) if 2.0 < t < dur - 2.0]
    cand = sorted(set(round(t, 2) for t in cand))

    raw = outdir / "_raw"
    raw.mkdir(parents=True, exist_ok=True)
    sigs = {}
    for i, t in enumerate(cand):
        f = raw / f"c{i:04d}.jpg"
        try:
            grab(video, t, f)
        except Exception:
            continue
        if f.exists() and f.stat().st_size > 3000 and flatness(f) >= 6:
            sigs[t] = (f, _sig(f))
    if not sigs:
        raise RuntimeError("抽帧全部失败（视频异常或时长过短）")

    def select(thr):
        kept, last = [], None
        for t in sorted(sigs):
            f, s = sigs[t]
            if last is not None and (t - last[2] < min_gap or
                                     float(np.abs(s - last[0]).mean()) < thr):
                continue
            kept.append((f, t))
            last = (s, t, t)
        return kept

    kept = []
    for thr in (3.0, 2.0, 1.2):
        kept = select(thr)
        if len(kept) >= max(4, max_frames * 0.6):
            break

    # 覆盖约束：若相邻帧间隔过大，从候选里补一帧，避免只覆盖片头
    def fill_gaps(kept, max_gap=35.0):
        kept = sorted(kept, key=lambda x: x[1])
        out = list(kept)
        for a, b in zip(kept, kept[1:]):
            if b[1] - a[1] <= max_gap:
                continue
            mid = (a[1] + b[1]) / 2
            near = min(sigs, key=lambda t: abs(t - mid))
            if all(abs(near - k[1]) > 5 for k in out):
                out.append((sigs[near][0], near))
        return sorted(out, key=lambda x: x[1])

    if dur > 60:
        kept = fill_gaps(kept)

    if len(kept) > max_frames:
        idx = sorted(set(round(i * (len(kept) - 1) / (max_frames - 1))
                          for i in range(max_frames)))
        kept = [kept[i] for i in idx]

    final = outdir / "frames"
    final.mkdir(exist_ok=True)
    for old in final.glob("*.jpg"):
        old.unlink()
    out = []
    for n, (f, t) in enumerate(kept, 1):
        dst = final / f"f{n:02d}_{int(t)//60:02d}m{int(t)%60:02d}s.jpg"
        f.replace(dst)
        out.append((dst, t))
    for f in raw.glob("*.jpg"):
        f.unlink()
    raw.rmdir()
    return out


# ---------------------------------------------------------------- prepare
def cmd_prepare(a):
    workdir = Path(a.out).expanduser()
    workdir.mkdir(parents=True, exist_ok=True)
    bv, url = normalize_url(a.url)
    log(f"[1/5] 输入 → {'本地文件' if bv == 'LOCAL' else url}")

    meta = get_meta(url)
    if getattr(a, "title", None):
        meta["title"] = a.title
    if getattr(a, "source_url", None):
        meta["webpage_url"] = a.source_url
    if getattr(a, "author", None):
        meta["uploader"] = a.author
    log(f"[2/5] 元信息: {meta['title']} ({int(meta['duration'])}s)")

    mp4 = workdir / "raw.mp4"
    if not mp4.exists():
        log("[3/5] 下载视频（≤720p，仅供抽帧）...")
        download(url, mp4)
    else:
        log("[3/5] 视频已存在，跳过下载")
    log(f"      大小 {mp4.stat().st_size/1e6:.1f} MB")

    if a.asr == "local":
        log("[4/5] 本地 whisper 转写（零成本）...")
        transcript, model_name, lang = local_asr(mp4, workdir)
        log(f"      模型 {model_name}｜语言 {lang}")
    else:
        log("[4/5] 文字稿（Cue Omni Reader 解析，可能 3-8 分钟）...")
        transcript = cue_transcript(url, workdir / "transcript.raw.txt")
        (workdir / "transcript.md").write_text(transcript)
        cjk = sum(1 for ch in transcript if "\u4e00" <= ch <= "\u9fff")
        lang = "zh" if cjk > len(transcript) * 0.15 else "en"
    items = parse_transcript(transcript)
    n_speech = sum(1 for i in items if i["kind"] == "speech")
    n_screen = sum(1 for i in items if i["kind"] == "screen")
    log(f"      口播 {n_speech} 条 / 画面文字 {n_screen} 条")

    log("[5/5] 抽帧 + 去重...")
    frames = pick_frames(mp4, workdir, max_frames=a.max_frames)
    log(f"      保留 {len(frames)} 张（已去重、去黑屏）")

    manifest = {"bv": bv, "url": url, "meta": meta, "lang": lang,
                "transcript_file": "transcript.md",
                "frame_count": len(frames),
                "frames": []}
    for dst, t in frames:
        sp = text_at(items, t, ("speech",))
        sc = text_at(items, t, ("screen",))
        manifest["frames"].append({
            "file": str(dst.relative_to(workdir)),
            "t": round(t, 1),
            "ts": f"{int(t)//60:02d}:{int(t)%60:02d}",
            "speech": (sp["text"] if sp else "")[:300],
            "screen": (sc["text"] if sc else "")[:300],
        })
    (workdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))

    log(f"\n完成 → {workdir}")
    log("下一步：写 summary.md（用 ### 【mm:ss–mm:ss】小标题分段），再跑 build")


# ---------------------------------------------------------------- build
SEC = re.compile(r"^###\s*【\s*(\d{1,2}):(\d{2})\s*[–\-—~]\s*(\d{1,2}):(\d{2})\s*】\s*(.+)$")
CHAP = re.compile(r"^##\s*【\s*(\d{1,2}):(\d{2})\s*[–\-—~]\s*(\d{1,2}):(\d{2})\s*】\s*(.+)$")


def parse_summary(md):
    """两层结构：## 章（作者分段） + ### 小节"""
    doc = {"title": "", "intro": [], "chapters": [], "outro": []}
    cur_ch = cur_sub = None
    for ln in md.splitlines():
        if ln.startswith("# ") and not doc["title"]:
            doc["title"] = ln[2:].strip()
            continue
        m = CHAP.match(ln.strip())
        if m:
            cur_ch = {"start": to_sec(m.group(1), m.group(2)),
                      "end": to_sec(m.group(3), m.group(4)),
                      "title": m.group(5).strip(), "subs": [], "body": []}
            doc["chapters"].append(cur_ch)
            cur_sub = None
            continue
        m = SEC.match(ln.strip())
        if m:
            cur_sub = {"start": to_sec(m.group(1), m.group(2)),
                       "end": to_sec(m.group(3), m.group(4)),
                       "title": m.group(5).strip(), "body": []}
            if cur_ch is None:
                cur_ch = {"start": cur_sub["start"], "end": cur_sub["end"],
                          "title": "", "subs": [], "body": []}
                doc["chapters"].append(cur_ch)
            cur_ch["subs"].append(cur_sub)
            continue
        if cur_sub is not None:
            cur_sub["body"].append(ln)
        elif cur_ch is not None:
            cur_ch["body"].append(ln)
        else:
            doc["intro"].append(ln)
    return doc


def iter_sections(doc):
    """扁平遍历所有小节（用于取帧）"""
    for ci, ch in enumerate(doc["chapters"], 1):
        for si, sub in enumerate(ch["subs"], 1):
            sub["_key"] = f"{ci}{si:02d}"
            yield ci, si, ch, sub


def iter_units(doc):
    """配图单元：有节就按节，没有节就把整章当一个单元（si=0）"""
    for ci, ch in enumerate(doc["chapters"], 1):
        if ch["subs"]:
            for si, sub in enumerate(ch["subs"], 1):
                yield ci, si, sub
        else:
            yield ci, 0, ch


def fmt_ts(t):
    return f"{int(t)//60:02d}:{int(t)%60:02d}"


def shrink(path, max_side=1200, quality=82):
    """把图片压到最长边 max_side，控制文档体积"""
    try:
        from PIL import Image
        im = Image.open(path)
        w, h = im.size
        if max(w, h) > max_side:
            r = max_side / max(w, h)
            im = im.resize((int(w * r), int(h * r)), Image.LANCZOS)
        if path.suffix.lower() in (".jpg", ".jpeg"):
            im.convert("RGB").save(path, quality=quality, optimize=True)
        else:
            im.save(path)
    except Exception:
        pass


def grab_for_section(video, start, end, outdir, idx):
    """在章节时间范围内取一帧：优先开头，跳过黑屏/纯色"""
    span = max(3.0, end - start)
    t0 = start + min(6.0, max(2.0, span / 6))
    for off in (0, 8, 16, 24, 32):
        t = t0 + off
        if t >= end:
            break
        f = outdir / f"s{idx:02d}.jpg"
        try:
            grab(video, t, f)
        except Exception:
            continue
        if f.exists() and f.stat().st_size > 3000 and flatness(f) >= 6:
            shrink(f)
            return f, t
        if f.exists():
            f.unlink()
    return None, None



def section_motion(video, start, end, tmpdir, cap=40):
    """章节内的运动强度序列（每秒一个样本）"""
    import numpy as np
    from PIL import Image
    span = end - start
    step = max(1.0, span / cap)
    ts = [start + i * step for i in range(int(span / step))]
    ts = [t for t in ts if t < end - 0.6][:cap]
    prev, diffs = None, []
    for i, t in enumerate(ts):
        f = tmpdir / f"m{i:03d}.jpg"
        try:
            grab(video, t, f)
        except Exception:
            continue
        if not f.exists():
            continue
        a = np.asarray(Image.open(f).convert("L").resize((96, 54)), dtype=np.float32)
        if prev is not None:
            diffs.append(float(np.abs(a - prev).mean()))
        prev = a
    for f in tmpdir.glob("*.jpg"):
        f.unlink()
    return diffs


def motion_peak_time(video, start, end, tmpdir, cap=60, win=2.0):
    """找"持续动作"的中心时刻：窗口内中位运动量最大，且排除硬切镜头"""
    import numpy as np
    from PIL import Image
    span = end - start
    step = 0.5
    ts = [start + i * step for i in range(int(span / step))]
    ts = [t for t in ts if t < end - 0.6][:cap]
    prev, samples = None, []
    for i, t in enumerate(ts):
        f = tmpdir / f"p{i:03d}.jpg"
        try:
            grab(video, t, f)
        except Exception:
            continue
        if not f.exists():
            continue
        a = np.asarray(Image.open(f).convert("L").resize((96, 54)), dtype=np.float32)
        if prev is not None:
            samples.append((t, float(np.abs(a - prev).mean())))
        prev = a
    for f in tmpdir.glob("*.jpg"):
        f.unlink()
    if not samples:
        return start + span / 2, 0.0
    best = (-1.0, samples[0][0])
    for t, _ in samples:
        w = [d for (tt, d) in samples if abs(tt - t) <= win]
        if not w:
            continue
        med = float(np.median(w))
        if max(w) > 25:          # 硬切镜头：打折
            med *= 0.4
        if med > best[0]:
            best = (med, t)
    return best[1], best[0]


def make_strip(video, center, gap, out_png, n=6, w=352, h=198):
    """把连续 n 帧拼成 3x2 网格，带时间戳"""
    from PIL import Image, ImageDraw
    total = (n - 1) * gap
    t0 = max(0.0, center - total / 2)
    tmpd = out_png.parent / "_strip_tmp"
    tmpd.mkdir(exist_ok=True)
    ims, times = [], []
    for i in range(n):
        t = t0 + i * gap
        f = tmpd / f"{i}.jpg"
        try:
            grab(video, t, f)
        except Exception:
            continue
        if not f.exists():
            continue
        im = Image.open(f).convert("RGB").resize((w, h))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 56, 18], fill=(0, 0, 0))
        d.text((4, 3), f"{int(t)//60:02d}:{int(t)%60:02d}", fill=(255, 255, 255))
        ims.append(im)
        times.append(t)
    for f in tmpd.glob("*.jpg"):
        f.unlink()
    tmpd.rmdir()
    if not ims:
        return None, []
    cols = 3
    rows = (len(ims) + cols - 1) // cols
    strip = Image.new("RGB", (cols * w + 4 * (cols + 1), rows * h + 4 * (rows + 1)),
                      (255, 255, 255))
    for i, im in enumerate(ims):
        r, c = divmod(i, cols)
        strip.paste(im, (4 + c * (w + 4), 4 + r * (h + 4)))
    strip.save(out_png, quality=82, optimize=True)
    return out_png, times


def make_gif(srcs, out_gif, fps=2, width=640):
    """由帧序列生成循环 GIF"""
    from PIL import Image
    if not srcs:
        return None
    d = out_gif.parent / "_gif_tmp"
    d.mkdir(exist_ok=True)
    for i, src in enumerate(srcs):
        Image.open(src).convert("RGB").save(d / f"g{i:02d}.jpg", quality=88)
    vf = f"scale={width}:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse"
    p = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-framerate", str(fps), "-i", str(d / "g%02d.jpg"),
             "-vf", vf, str(out_gif)], check=False, timeout=300)
    for f in d.glob("*.jpg"):
        f.unlink()
    d.rmdir()
    return out_gif if out_gif.exists() else None



def apply_size(run, pt):
    """同时写 w:sz 与 w:szCs（缺 szCs 时 WPS 会回退到默认字号）"""
    from docx.shared import Pt
    from docx.oxml.ns import qn
    run.font.size = Pt(pt)
    rPr = run._r.get_or_add_rPr()
    szCs = rPr.find(qn("w:szCs"))
    if szCs is None:
        szCs = rPr.makeelement(qn("w:szCs"), {})
        rPr.append(szCs)
    szCs.set(qn("w:val"), str(int(pt * 2)))


def fix_doc_defaults(D):
    """显式设文档默认字体，去掉对主题字体（Calibri/Cambria，无中文字形）的依赖"""
    from docx.oxml.ns import qn
    el = D.styles.element
    rPrDefault = el.find(qn("w:docDefaults") + "/" + qn("w:rPrDefault"))
    if rPrDefault is None:
        return
    rPr = rPrDefault.find(qn("w:rPr"))
    if rPr is None:
        return
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = rPr.makeelement(qn("w:rFonts"), {})
        rPr.insert(0, rFonts)
    for a in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rFonts.get(qn(a)) is not None:
            del rFonts.attrib[qn(a)]
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rFonts.set(qn(a), "PingFang SC")


def _add_rich(par, text, base_bold=False, italic=False, size=None, color=None):
    """解析 **加粗** 并写入段落，可选整体斜体/字号/颜色"""
    import re as _re
    from docx.shared import Pt, RGBColor
    for i, seg in enumerate(_re.split(r"\*\*(.+?)\*\*", text)):
        if not seg:
            continue
        run = par.add_run(seg)
        if base_bold or i % 2 == 1:
            run.bold = True
        if italic:
            run.italic = True
        if size:
            apply_size(run, size)
        if color:
            run.font.color.rgb = RGBColor(*color)


def _bottom_border(par, color="D9D9D9", sz=6):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    pPr = par._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(sz))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    pBdr.append(bottom)
    pPr.append(pBdr)


def _bookmark(par, name, bid):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    st = OxmlElement("w:bookmarkStart")
    st.set(qn("w:id"), str(bid))
    st.set(qn("w:name"), name)
    en = OxmlElement("w:bookmarkEnd")
    en.set(qn("w:id"), str(bid))
    par._p.insert(0, st)
    par._p.append(en)


def _add_internal_link(par, anchor, text, size=10.5, color=(0x22, 0x55, 0x99), bold=False):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    hl = OxmlElement("w:hyperlink")
    hl.set(qn("w:anchor"), anchor)
    r = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    c = OxmlElement("w:color"); c.set(qn("w:val"), f"{color[0]:02X}{color[1]:02X}{color[2]:02X}")
    rPr.append(c)
    sz = OxmlElement("w:sz"); sz.set(qn("w:val"), str(int(size * 2))); rPr.append(sz)
    szCs = OxmlElement("w:szCs"); szCs.set(qn("w:val"), str(int(size * 2))); rPr.append(szCs)
    if bold:
        rPr.append(OxmlElement("w:b"))
    r.append(rPr)
    t = OxmlElement("w:t"); t.text = text; t.set(qn("xml:space"), "preserve")
    r.append(t)
    hl.append(r)
    par._p.append(hl)


def _add_toc_field(D):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    p = D.add_paragraph()
    r1 = p.add_run()
    fc = OxmlElement("w:fldChar")
    fc.set(qn("w:fldCharType"), "begin")
    r1._r.append(fc)
    r2 = p.add_run()
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = 'TOC \\o "1-2" \\h \\z \\u'
    r2._r.append(it)
    r3 = p.add_run()
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    r3._r.append(sep)
    hint = p.add_run("（右键此处 →「更新域」→「更新整个目录」，生成可点击目录）")
    apply_size(hint, 9)
    hint.font.color.rgb = RGBColor(0x99, 0x99, 0x99)
    r5 = p.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    r5._r.append(end)


def _add_page_numbers(D):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    footer = D.sections[0].footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    run._r.addnext(fld)


def render_pairs(lines, keep_headings=False):
    """把 [EN]/[ZH]/列表/引用 归一成 (kind, text)"""
    out = []
    for ln in lines:
        t = ln.strip()
        if not t or t.startswith("---"):
            continue
        if t.startswith("#"):
            if keep_headings:
                out.append(("h", t.lstrip("#").strip()))
            continue
        if t.upper().startswith("[EN]"):
            out.append(("en", t[4:].strip()))
        elif t.upper().startswith("[ZH]"):
            out.append(("zh", t[4:].strip()))
        elif t.startswith("- "):
            out.append(("li", t[2:]))
        elif t.startswith("> "):
            out.append(("quote", t[2:]))
        else:
            out.append(("p", t))
    return out


def build_markdown(doc, manifest, out_md, frames_dir_rel):
    m = manifest["meta"]
    L = [f"# {doc['title'] or m['title']}\n"]
    L.append(f"> 来源：{manifest['meta'].get('webpage_url') or manifest['url']}  \n"
             f"> 作者：{m['uploader']} ｜ 时长：{int(m['duration'])//60} 分 {int(m['duration'])%60} 秒 ｜ "
             f"生成：{datetime.now():%Y-%m-%d %H:%M}\n")

    if doc["chapters"]:
        L.append("## 目录\n")
        for ci, ch in enumerate(doc["chapters"], 1):
            if ch["title"]:
                L.append(f"{ci}. [{ch['title']}](#ch{ci})　〔{fmt_ts(ch['start'])}〕")
            for si, sub in enumerate(ch["subs"], 1):
                L.append(f"    - [{ci}.{si} {sub['title']}](#s{ci}-{si})　〔{fmt_ts(sub['start'])}〕")
        L.append("")

    for kind, text in render_pairs(doc["intro"], keep_headings=True):
        if kind == "h":
            L.append(f"## {text}")
        else:
            L.append("> " + text if kind == "quote" else text)
    L.append("")

    for ci, ch in enumerate(doc["chapters"], 1):
        L.append(f'<a id="ch{ci}"></a>')
        L.append("")
        L.append(f"## {ci}. {ch['title']}")
        L.append("")
        L.append(f"<sub>〔{fmt_ts(ch['start'])} – {fmt_ts(ch['end'])}〕</sub>")
        L.append("")
        for kind, text in render_pairs(ch["body"]):
            L.append("> " + text if kind == "quote" else text)
        if not ch["subs"] and ch.get("img"):
            use = ch.get("gif") or ch["img"]
            nm = Path(use).name
            L.append("")
            L.append(f"![{fmt_ts(ch['img_t'])}]({frames_dir_rel}/{nm})")
            L.append("")
            L.append(f"*〔{fmt_ts(ch['img_t'])}〕画面*")
        for si, sub in enumerate(ch["subs"], 1):
            L.append("")
            L.append(f'<a id="s{ci}-{si}"></a>')
            L.append("")
            L.append(f"### {ci}.{si} {sub['title']}")
            L.append("")
            L.append(f"<sub>〔{fmt_ts(sub['start'])} – {fmt_ts(sub['end'])}〕</sub>")
            L.append("")
            for kind, text in render_pairs(sub["body"]):
                L.append("> " + text if kind == "quote" else text)
            if sub.get("img"):
                use = sub.get("gif") or sub["img"]
                nm = Path(use).name
                if sub.get("kind") == "strip":
                    cap = (f"〔{fmt_ts(sub['img_t'])}–{fmt_ts(sub.get('img_t2', sub['img_t']))}〕"
                           f"连续动作 · 每 {sub.get('gap')}s 一帧")
                else:
                    cap = f"〔{fmt_ts(sub['img_t'])}〕画面"
                L.append("")
                L.append(f"![{cap}]({frames_dir_rel}/{nm})")
                L.append("")
                L.append(f"*{cap}*")
        L.append("")
        L.append("[↑ 返回目录](#目录)")
        L.append("")
        L.append("---")

    for kind, text in render_pairs(doc["outro"], keep_headings=True):
        if kind == "h":
            L.append(f"## {text}")
        else:
            L.append("> " + text if kind == "quote" else text)
    out_md.write_text("\n".join(L) + "\n")


def _insert_pic(D, unit, WD_ALIGN_PARAGRAPH, Cm):
    """插入一张图 + 时间戳图注（章/节通用）"""
    from PIL import Image as _Img
    from docx.shared import Pt, RGBColor
    img = Path(unit["img"])
    if not img.exists():
        return
    is_strip = unit.get("kind") == "strip"
    w0, h0 = _Img.open(img).size
    portrait = h0 > w0 * 1.15
    if portrait:
        D.add_picture(str(img), height=Cm(18.5))
    else:
        D.add_picture(str(img), width=Cm(15.5) if is_strip else Cm(13.5))
    D.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap = D.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if is_strip:
        label = (f"〔{fmt_ts(unit['img_t'])}–{fmt_ts(unit.get('img_t2', unit['img_t']))}〕"
                 f"连续动作 · 每 {unit.get('gap')}s 一帧")
    else:
        label = f"〔{fmt_ts(unit['img_t'])}〕画面"
    r = cap.add_run(label)
    apply_size(r, 9)
    r.font.color.rgb = RGBColor(0xAA, 0xAA, 0xAA)


def build_docx(doc, manifest, out_docx, workdir):
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    m = manifest["meta"]
    D = Document()
    fix_doc_defaults(D)
    st = D.styles["Normal"]
    st.font.name = "PingFang SC"
    st.font.size = Pt(10.5)
    st.paragraph_format.line_spacing = 1.5
    st.paragraph_format.space_after = Pt(8)
    for nm, sz in (("Heading 1", 17), ("Heading 2", 13)):
        try:
            hs = D.styles[nm]
            hs.font.name = "PingFang SC"
            hs.font.size = Pt(sz)
            hs.font.bold = True
        except KeyError:
            pass

    # 封面
    for _ in range(3):
        D.add_paragraph()
    tp = D.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tr = tp.add_run(doc["title"] or m["title"])
    tr.bold = True
    apply_size(tr, 22)

    sp = D.add_paragraph()
    sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = sp.add_run("视频文稿 · 中英对照" if manifest.get("lang") == "en" else "视频文稿")
    apply_size(sr, 10.5)
    sr.font.color.rgb = RGBColor(0x88, 0x88, 0x88)

    D.add_paragraph()
    meta_lines = [
        ("来源", manifest["meta"].get("webpage_url") or manifest["url"]),
        ("作者", m["uploader"]),
        ("时长", f"{int(m['duration'])//60} 分 {int(m['duration'])%60} 秒"),
        ("章节", f"{len(doc['chapters'])} 章 / {sum(len(c['subs']) for c in doc['chapters'])} 节"),
        ("生成", f"{datetime.now():%Y-%m-%d %H:%M}"),
    ]
    for k, v in meta_lines:
        p = D.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pk = p.add_run(f"{k}   ")
        apply_size(pk, 9)
        pk.font.color.rgb = RGBColor(0xAA, 0xAA, 0xAA)
        pv = p.add_run(v)
        apply_size(pv, 9)
        pv.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    D.add_page_break()

    # 目录
    h = D.add_paragraph()
    hr = h.add_run("目 录")
    hr.bold = True
    apply_size(hr, 15)
    _bottom_border(h, "DDDDDD", 8)
    D.add_paragraph()
    for ci, ch in enumerate(doc["chapters"], 1):
        pch = D.add_paragraph()
        pch.paragraph_format.space_before = Pt(6)
        pch.paragraph_format.space_after = Pt(1)
        _add_internal_link(pch, f"ch{ci}", f"{ci:02d}  {ch['title']}", size=11, bold=True,
                           color=(0x1A, 0x1A, 0x1A))
        tt = pch.add_run(f"　〔{fmt_ts(ch['start'])}〕")
        apply_size(tt, 9)
        tt.font.color.rgb = RGBColor(0xAA, 0xAA, 0xAA)
        for si, sub in enumerate(ch["subs"], 1):
            psub = D.add_paragraph()
            psub.paragraph_format.left_indent = Cm(0.9)
            psub.paragraph_format.space_after = Pt(0)
            _add_internal_link(psub, f"s{ci}-{si}", f"{ci}.{si}  {sub['title']}", size=9.5,
                               color=(0x44, 0x44, 0x44))
    D.add_page_break()

    # 导读
    intro_pairs = render_pairs(doc["intro"])
    if intro_pairs:
        hh = D.add_paragraph()
        hhr = hh.add_run("导读")
        hhr.bold = True
        apply_size(hhr, 13)
        _bottom_border(hh, "DDDDDD", 6)
        D.add_paragraph()
        for kind, text in intro_pairs:
            if kind == "li":
                _add_rich(D.add_paragraph(style="List Bullet"), text)
            elif kind == "quote":
                q = D.add_paragraph()
                r = q.add_run(text)
                r.italic = True
                r.font.color.rgb = RGBColor(0x60, 0x60, 0x60)
            elif kind == "en":
                _add_rich(D.add_paragraph(), text, italic=True, size=9, color=(0x8A, 0x8A, 0x8A))
            else:
                _add_rich(D.add_paragraph(), text)
        D.add_page_break()

    # 正文
    for ci, ch in enumerate(doc["chapters"], 1):
        hp = D.add_heading("", level=1)
        _bookmark(hp, f"ch{ci}", 1000 + ci)
        hp.paragraph_format.space_before = Pt(4)
        hp.paragraph_format.space_after = Pt(2)
        num = hp.add_run(f"{ci:02d}  ")
        num.bold = True
        apply_size(num, 15)
        num.font.color.rgb = RGBColor(0xBB, 0xBB, 0xBB)
        tt = hp.add_run(ch["title"])
        tt.bold = True
        apply_size(tt, 17)
        tt.font.color.rgb = RGBColor(0x1A, 0x1A, 0x1A)
        _bottom_border(hp, "CCCCCC", 10)

        ts = D.add_paragraph()
        tsr = ts.add_run(f"〔{fmt_ts(ch['start'])} – {fmt_ts(ch['end'])}〕")
        apply_size(tsr, 9)
        tsr.font.color.rgb = RGBColor(0x99, 0x99, 0x99)
        ts.paragraph_format.space_after = Pt(10)

        for kind, text in render_pairs(ch["body"]):
            if kind == "li":
                _add_rich(D.add_paragraph(style="List Bullet"), text)
            elif kind == "quote":
                q = D.add_paragraph()
                r = q.add_run(text)
                r.italic = True
                r.font.color.rgb = RGBColor(0x60, 0x60, 0x60)
            else:
                _add_rich(D.add_paragraph(), text)

        if not ch["subs"] and ch.get("img"):
            _insert_pic(D, ch, WD_ALIGN_PARAGRAPH, Cm)

        for si, sub in enumerate(ch["subs"], 1):
            sh = D.add_heading(f"{ci}.{si}  {sub['title']}", 2)
            _bookmark(sh, f"s{ci}-{si}", 2000 + ci * 10 + si)
            sh.paragraph_format.space_before = Pt(14)
            sh.paragraph_format.space_after = Pt(2)
            sts = D.add_paragraph()
            stsr = sts.add_run(f"〔{fmt_ts(sub['start'])} – {fmt_ts(sub['end'])}〕")
            apply_size(stsr, 9)
            stsr.font.color.rgb = RGBColor(0xB0, 0xB0, 0xB0)
            sts.paragraph_format.space_after = Pt(8)

            for kind, text in render_pairs(sub["body"]):
                if kind == "li":
                    _add_rich(D.add_paragraph(style="List Bullet"), text)
                elif kind == "quote":
                    q = D.add_paragraph()
                    r = q.add_run(text)
                    r.italic = True
                    r.font.color.rgb = RGBColor(0x60, 0x60, 0x60)
                elif kind == "en":
                    pEN = D.add_paragraph()
                    pEN.paragraph_format.space_after = Pt(2)
                    _add_rich(pEN, text, italic=True, size=9, color=(0x8A, 0x8A, 0x8A))
                elif kind == "zh":
                    pZH = D.add_paragraph()
                    pZH.paragraph_format.space_after = Pt(8)
                    _add_rich(pZH, text)
                else:
                    _add_rich(D.add_paragraph(), text)

            if sub.get("img"):
                img = Path(sub["img"])
                if img.exists():
                    is_strip = sub.get("kind") == "strip"
                    from PIL import Image as _Img
                    w0, h0 = _Img.open(img).size
                    portrait = h0 > w0 * 1.15          # 竖屏/竖长图
                    if portrait:
                        D.add_picture(str(img), height=Cm(18.5))   # 限高，避免超页
                    else:
                        D.add_picture(str(img), width=Cm(15.5) if is_strip else Cm(13.5))
                    D.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                    cap = D.add_paragraph()
                    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    if is_strip:
                        label = (f"〔{fmt_ts(sub['img_t'])}–{fmt_ts(sub.get('img_t2', sub['img_t']))}〕"
                                 f"连续动作 · 每 {sub.get('gap')}s 一帧")
                    else:
                        label = f"〔{fmt_ts(sub['img_t'])}〕画面"
                    r = cap.add_run(label)
                    apply_size(r, 9)
                    r.font.color.rgb = RGBColor(0xAA, 0xAA, 0xAA)

        if ci < len(doc["chapters"]):
            D.add_page_break()

    outro_pairs = render_pairs(doc["outro"])
    if outro_pairs:
        D.add_page_break()
        oh = D.add_paragraph()
        ohr = oh.add_run("说明")
        ohr.bold = True
        apply_size(ohr, 13)
        _bottom_border(oh, "DDDDDD", 6)
        D.add_paragraph()
        for kind, text in outro_pairs:
            if kind == "li":
                _add_rich(D.add_paragraph(style="List Bullet"), text)
            else:
                _add_rich(D.add_paragraph(), text)

    _add_page_numbers(D)
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    D.save(str(out_docx))


def cmd_build(a):
    workdir = Path(a.dir).expanduser()
    manifest = json.loads((workdir / "manifest.json").read_text())
    summary = Path(a.md).expanduser() if a.md else workdir / "summary.md"
    if not summary.exists():
        sys.exit(f"找不到 {summary}，先写 summary.md")
    doc = parse_summary(summary.read_text())
    if not doc["chapters"]:
        sys.exit("summary.md 里没有 ##/### 【mm:ss–mm:ss】 分段标题，无法对应截图")

    # 按小节取帧：截图与该节文字绑定
    video = workdir / "raw.mp4"
    secdir = workdir / "frames_sec"
    secdir.mkdir(exist_ok=True)
    for old in list(secdir.glob("*.jpg")) + list(secdir.glob("*.gif")):
        old.unlink()
    if video.exists():
        tmpscore = workdir / "_mscore"
        tmpscore.mkdir(exist_ok=True)
        subs = list(iter_units(doc))

        # 第一遍：算每节的"持续动作分"
        scored = []
        for ci, si, sub in subs:
            span = sub["end"] - sub["start"]
            cap = 24 if span > 180 else 40        # 长节降采样，控制耗时
            center, score = motion_peak_time(video, sub["start"], sub["end"], tmpscore, cap=cap)
            scored.append((ci, si, sub, center, score, span))

        import statistics
        vals = [x[4] for x in scored] or [0.0]
        med = statistics.median(vals)
        thr = max(6.0, med * 1.7)          # 只有明显高于全片水平的才算"有动作"
        thr_fast = max(12.0, med * 2.8)

        # 第二遍：按相对水平出图
        for ci, si, sub, center, score, span in scored:
            if score < thr:
                f, t = grab_for_section(video, sub["start"], sub["end"], secdir, ci * 100 + si)
                sub["img"] = str(f) if f else None
                sub["img_t"] = t
                sub["kind"] = "single"
            else:
                gap = 0.7 if score >= thr_fast else 1.5
                png = secdir / f"strip{ci:02d}{si:02d}.jpg"
                out, times = make_strip(video, center, gap, png)
                sub["img"] = str(out) if out else None
                sub["img_t"] = times[0] if times else center
                sub["img_t2"] = times[-1] if times else center
                sub["kind"] = "strip"
                sub["gap"] = gap
                if out and a.gif:
                    srcs = [str(secdir / f"_gs{ci}{si}_{k}.jpg") for k in range(6)]
                    for k, tt in enumerate(times):
                        try:
                            grab(video, tt, Path(srcs[k]))
                        except Exception:
                            pass
                    got = make_gif([x for x in srcs if Path(x).exists()],
                                   secdir / f"strip{ci:02d}{si:02d}.gif")
                    sub["gif"] = str(got) if got else None
                    for x in srcs:
                        Path(x).unlink(missing_ok=True)
            log(f"  {ci}.{si} 持续分 {score:5.1f}（阈值 {thr:.1f}）→ {sub['kind']}"
                + (f" (间隔 {sub['gap']}s)" if sub["kind"] == "strip" else ""))
        tmpscore.rmdir()
        n = sum(1 for _, _, x in iter_units(doc) if x.get("img"))
        log(f"配图: {n} 节（全片中位分 {med:.1f}）")

    base = a.name or manifest["meta"]["title"][:40].replace("/", "_")
    out = Path(a.output).expanduser() if a.output else (Path.home() / "Documents/video-digests")
    out.mkdir(parents=True, exist_ok=True)
    docx_p = out / f"{base}.docx"
    md_p = out / f"{base}.md"
    md_img = out / f"{base}_frames"
    md_img.mkdir(exist_ok=True)
    for _, _, sub in iter_units(doc):
        for key in ("img", "gif"):
            if sub.get(key):
                src = Path(sub[key])
                if src.exists():
                    (md_img / src.name).write_bytes(src.read_bytes())

    build_markdown(doc, manifest, md_p, md_img.name)
    build_docx(doc, manifest, docx_p, workdir)
    log(f"✅ docx: {docx_p}")
    log(f"✅ md  : {md_p}")
    log(f"   图  : {md_img}/ ({len(manifest['frames'])} 张)")


def main():
    ap = argparse.ArgumentParser(description="视频 → 文案+截图 → 文档")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("prepare", help="下载+解析+抽帧")
    p1.add_argument("url")
    p1.add_argument("-o", "--out", default="~/Documents/video-digests/_work")
    p1.add_argument("--max-frames", type=int, default=12)
    p1.add_argument("--source-url", help="来源链接（本地文件时手动指定）")
    p1.add_argument("--author", help="作者/账号名（本地文件时手动指定）")
    p1.add_argument("--title", help="标题（本地文件时手动指定）")
    p1.add_argument("--asr", choices=["local", "cue"], default="local",
                    help="local=本地 whisper（默认，免费）；cue=远程解析")
    p1.set_defaults(func=cmd_prepare)

    p2 = sub.add_parser("build", help="渲染 docx + md")
    p2.add_argument("dir")
    p2.add_argument("--md", help="summary.md 路径（默认 <dir>/summary.md）")
    p2.add_argument("--output", help="输出目录")
    p2.add_argument("--name", help="输出文件名（不含扩展名）")
    p2.add_argument("--gif", action="store_true", help="为连续帧章节额外生成 GIF（md 用）")
    p2.set_defaults(func=cmd_build)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
