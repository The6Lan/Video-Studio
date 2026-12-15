#!/usr/bin/env python3
"""
video-studio server — 本地视频转写工作台

浏览器打开 http://127.0.0.1:8765
后端只用 Python 标准库，零依赖。
"""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

HOME = Path.home()
_local_scripts = Path(__file__).parent / "scripts"
SKILL = _local_scripts if (_local_scripts / "vd.py").exists() else HOME / ".agents/skills/video-to-doc/scripts"
VD = SKILL / "vd.py"
ARTICLE = SKILL / "article.py"
COMMENTS = SKILL / "comments.py"
CROP = SKILL / "crop_images.py"
CHECK = SKILL / "check_doc.py"
BIN = HOME / ".local/share/video-to-doc/bin"
BIN.mkdir(parents=True, exist_ok=True)
OCR_BIN = BIN / "ocr"


def ensure_ocr():
    """OCR 二进制放稳定目录（/tmp 会被系统清理），缺失时用包内 swift 源码现编"""
    if OCR_BIN.exists():
        return OCR_BIN.exists()
    src = SKILL / "ocr.swift"
    if not src.exists():
        return False
    try:
        subprocess.run(["swiftc", "-O", str(src), "-o", str(OCR_BIN)],
                       capture_output=True, timeout=180)
    except Exception:
        return False
    return OCR_BIN.exists()
XHS_WORK = HOME / ".local/share/video-to-doc/xhs-work"
FEEDGRAB = HOME / "venvs/feedgrab/bin/feedgrab"
OUT_DIR = HOME / "Documents/video-digests"
STUDIO = HOME / ".local/share/video-to-doc/studio"
JOBS = STUDIO / "jobs"
WORK = STUDIO / "work"
for d in (JOBS, WORK, OUT_DIR):
    d.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("STUDIO_PORT", "8765"))
PRESETS = STUDIO / "presets.json"
UPLOADS = STUDIO / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)
JOB_QUEUE = queue.Queue()
CNY = 7.2          # 美元→人民币


# ---------------------------------------------------------------- 配置
def deepseek_conf():
    """优先读环境变量（给别的机器用），没有就从本机 openclaw 配置读"""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
    if key:
        return base, key, model
    p = HOME / ".openclaw/openclaw.json"
    d = json.loads(p.read_text())
    prov = d["models"]["providers"]["custom-api-deepseek-com"]
    return prov["baseUrl"].rstrip("/"), prov["apiKey"], "deepseek-v4-pro"


# ---------------------------------------------------------------- 任务状态
class Job:
    def __init__(self, jid, url, kind):
        self.id = jid
        self.url = url
        self.kind = kind
        self.status = "queued"       # queued|running|done|failed
        self.stage = ""
        self.steps = []              # [{key,label,state}]
        self.logs = []
        self.started = time.time()
        self.ended = None
        self.result = {}             # {name, docx, md}
        self.error = ""
        self.phase = []              # 已完成的阶段 key，用于断点续跑
        self.tokens_in = 0
        self.tokens_out = 0
        self.cost_cny = 0.0
        self.order = 0               # 队列序号
        self.lock = threading.Lock()

    def path(self):
        return JOBS / f"{self.id}.json"

    def snapshot(self):
        with self.lock:
            return {
                "id": self.id, "url": self.url, "kind": self.kind,
                "status": self.status, "stage": self.stage,
                "steps": self.steps, "logs": self.logs[-400:],
                "elapsed": int((self.ended or time.time()) - self.started),
                "result": self.result, "error": self.error,
                "phase": self.phase, "cost_cny": round(self.cost_cny, 4),
                "tokens_in": self.tokens_in, "tokens_out": self.tokens_out,
                "order": self.order,
            }

    def save(self):
        snap = self.snapshot()
        self.path().write_text(json.dumps(snap, ensure_ascii=False))

    def log(self, msg):
        with self.lock:
            self.logs.append({"t": int(time.time() - self.started), "m": str(msg)[:2000]})
        self.save()

    def set_stage(self, key):
        self.stage = key
        with self.lock:
            for s in self.steps:
                if s["key"] == key:
                    s["state"] = "running"
                elif s["state"] == "running":
                    s["state"] = "done"
        self.save()

    def done(self, result):
        with self.lock:
            self.status = "done"
            self.result = result
            for s in self.steps:
                if s["state"] != "done":
                    s["state"] = "done"
        self.ended = time.time()
        self.save()

    def fail(self, err):
        with self.lock:
            self.status = "failed"
            self.error = str(err)[:2000]
            for s in self.steps:
                if s["state"] == "running":
                    s["state"] = "failed"
        self.ended = time.time()
        self.save()


JOBS_MEM = {}


def get_job(jid):
    if jid in JOBS_MEM:
        return JOBS_MEM[jid]
    p = JOBS / f"{jid}.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text())
    j = Job(d["id"], d["url"], d["kind"])
    j.status, j.stage, j.steps, j.logs = d["status"], d["stage"], d["steps"], d["logs"]
    j.result, j.error, j.started = d["result"], d["error"], time.time() - d.get("elapsed", 0)
    j.phase = d.get("phase", [])
    j.cost_cny = d.get("cost_cny", 0.0)
    j.tokens_in = d.get("tokens_in", 0)
    j.tokens_out = d.get("tokens_out", 0)
    j.order = d.get("order", 0)
    JOBS_MEM[jid] = j
    return j


# ---------------------------------------------------------------- 工具
def run_stream(cmd, job, cwd=None, prefix=""):
    """跑子进程，把输出实时推进日志"""
    job.log(f"$ {' '.join(str(c) for c in cmd[:6])}{' …' if len(cmd) > 6 else ''}")
    p = subprocess.Popen([str(c) for c in cmd], cwd=str(cwd) if cwd else None,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, bufsize=1, env={**os.environ, "PYTHONUNBUFFERED": "1"})
    out = []
    for line in p.stdout:
        line = line.rstrip()
        if not line:
            continue
        out.append(line)
        job.log(prefix + line)
    p.wait()
    if p.returncode != 0:
        raise RuntimeError(f"命令失败（{p.returncode}）：{cmd[0]}\n" + "\n".join(out[-8:]))
    return "\n".join(out)


def llm(messages, max_tokens=16000, temperature=0.3):
    base, key, model = deepseek_conf()
    import urllib.request
    body = json.dumps({"model": model, "messages": messages,
                       "max_tokens": max_tokens, "temperature": temperature}).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + key})
    last = None
    for attempt in range(3):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=600).read())
            msg = r["choices"][0]["message"]
            u = r.get("usage") or {}
            return (msg.get("content") or "").strip(), u
        except Exception as e:
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"模型调用失败: {last}")


def detect_kind(url):
    u = url.lower()
    if "xiaohongshu.com" in u:
        return "xhs"
    if any(k in u for k in ("bilibili.com", "b23.tv", "youtube.com", "youtu.be", "douyin.com", "iesdouyin")):
        return "video"
    if Path(url).expanduser().exists():
        return "video"
    return "unknown"


# ---------------------------------------------------------------- 文稿提示词
FORMAT_SPEC = """输出严格遵循下面的 Markdown 结构：

# <文章标题>

## 导读
<3-5 句总览：这篇讲了什么、结构是什么、读者能得到什么>

## 【mm:ss–mm:ss】<章节标题>

> 本章导读：<一句话，说明这一章在回答什么问题>

正文段落……

### 【mm:ss–mm:ss】<小节标题>
正文……

写作要求：
1. 精编：删掉"然后啊""就是说""OK吗""好的好的"这类语气词与重复，合并碎句，补齐标点；**不改观点、不删内容、不打乱顺序**
2. 中文视频只写中文；英文视频写成中英对照，格式为：
[EN] <原文一句>
[ZH] <对应中文翻译>
   一段英文配一段中文，逐句对应
3. 关键数字、对比关系做成 Markdown 表格
4. 并列的要点（如"五个重点"）做成编号列表
5. 章节按内容切分，每章 40–90 秒的量；不要按 ASR 行机械切
6. 不要写"本文由AI生成"之类的话；不要加原文没有的内容
"""


def write_video_doc(job, workdir, lang, meta):
    transcript = (workdir / "transcript.md").read_text()
    if len(transcript) > 60000:
        transcript = transcript[:60000] + "\n…（后续略）"
    bilingual = lang and not lang.startswith("zh")
    job.log(f"调用模型写文稿（{'中英对照' if bilingual else '中文'}，文稿 {len(transcript)} 字）…")
    prompt = f"""你在整理一篇视频文稿。下面是视频的语音转写（带时间戳），请把它整理成一篇可阅读的文章。

视频信息：标题《{meta.get('title','')}》，作者 {meta.get('uploader','')}，时长 {int(meta.get('duration',0))//60} 分钟。
原语言：{"英文" if bilingual else "中文"}。

{FORMAT_SPEC}

{"注意：这是英文视频，必须按中英对照输出（[EN]/[ZH]）。" if bilingual else "注意：这是中文视频，只输出中文。"}

转写原文：
---
{transcript}
---
"""
    md, usage = llm([{"role": "user", "content": prompt}], max_tokens=16000)
    job.tokens_in += int(usage.get("prompt_tokens") or 0)
    job.tokens_out += int(usage.get("completion_tokens") or 0)
    md = re.sub(r"^```(?:markdown)?\s*", "", md)
    md = re.sub(r"\s*```$", "", md)
    (workdir / "summary.md").write_text(md)
    job.log(f"文稿完成：{len(md)} 字")
    return md


# ---------------------------------------------------------------- 视频流水线
def pipeline_video(job):
    url = job.url
    job.steps = [
        {"key": "prep", "label": "下载 / 转写 / 抽帧", "state": "pending"},
        {"key": "write", "label": "写文稿", "state": "pending"},
        {"key": "build", "label": "排版成文档", "state": "pending"},
        {"key": "check", "label": "交付自查", "state": "pending"},
    ]
    workdir = WORK / job.id
    resumable = (workdir / "transcript.md").exists() and (workdir / "manifest.json").exists()
    job.set_stage("prep")
    if resumable and job.phase and "prep" in job.phase:
        job.log("⏩ 已有素材，跳过下载/转写/抽帧（复用上次结果）")
    else:
        if workdir.exists():
            shutil.rmtree(workdir)
        workdir.mkdir(parents=True)
        env_extra = {"VD_PROXY": os.environ.get("VD_PROXY", "http://127.0.0.1:7897")}
        os.environ.update(env_extra)
        run_stream([sys.executable, "-u", VD, "prepare", url, "-o", workdir], job)

    meta = {}
    mp = workdir / "manifest.json"
    if mp.exists():
        meta = json.loads(mp.read_text()).get("meta", {})
    lang = json.loads(mp.read_text()).get("lang", "zh") if mp.exists() else "zh"
    job.log(f"语言：{lang}｜标题：{meta.get('title','')}｜时长 {int(meta.get('duration',0))}s")
    if "prep" not in job.phase:
        job.phase.append("prep"); job.save()

    job.set_stage("write")
    if (workdir / "summary.md").exists() and "write" in job.phase:
        job.log("⏩ 文稿已存在，跳过写作")
    else:
        write_video_doc(job, workdir, lang, meta)
    if "write" not in job.phase:
        job.phase.append("write"); job.save()

    job.set_stage("build")
    name = f"{meta.get('title','video')[:40]}"
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    run_stream([sys.executable, "-u", VD, "build", workdir, "--name", name, "--gif"], job)

    docx = OUT_DIR / f"{name}.docx"
    md = OUT_DIR / f"{name}.md"

    job.set_stage("check")
    chars = max(600, int(meta.get("duration", 0) / 60 * 150))
    try:
        r = subprocess.run([sys.executable, CHECK, str(docx), "--min-chars", str(chars)],
                           capture_output=True, text=True, timeout=120)
        for line in (r.stdout or "").splitlines():
            if line.strip():
                job.log(line)
        if r.returncode != 0:
            job.log("⚠️ 自查未全过（见上），文档仍可下载")
    except Exception as e:
        job.log(f"自查跳过：{str(e)[:80]}")

    job.cost_cny = (job.tokens_in * 0.15 + job.tokens_out * 0.6) / 1e6 * CNY
    job.done({"name": name, "docx": str(docx), "md": str(md)})


# ---------------------------------------------------------------- 小红书流水线
def pipeline_xhs(job):
    job.steps = [
        {"key": "fetch", "label": "抓取笔记与评论", "state": "pending"},
        {"key": "media", "label": "下载 / 抠图 / OCR", "state": "pending"},
        {"key": "write", "label": "整理成文章", "state": "pending"},
        {"key": "build", "label": "排版成文档", "state": "pending"},
        {"key": "check", "label": "交付自查", "state": "pending"},
    ]
    workdir = WORK / job.id
    workdir.mkdir(parents=True, exist_ok=True)

    job.set_stage("fetch")
    env = {**os.environ, "OUTPUT_DIR": str(workdir / "out"),
           "XHS_FETCH_COMMENTS": "true", "XHS_MAX_COMMENTS": "100",
           "XHS_DOWNLOAD_MEDIA": "true", "PATH": f"{FEEDGRAB.parent}:{os.environ.get('PATH','')}"}
    p = subprocess.run([str(FEEDGRAB), job.url], cwd=str(XHS_WORK), env=env,
                       capture_output=True, text=True, timeout=600)
    job.log((p.stdout or "")[-800:])
    if p.returncode != 0:
        raise RuntimeError("抓取失败：" + (p.stderr or p.stdout or "")[-500:])
    mds = list((workdir / "out").rglob("*.md"))
    if not mds:
        raise RuntimeError("没拿到笔记内容（可能需要重新登录：feedgrab login xhs）")
    note_md = mds[0]
    job.log(f"笔记：{note_md.name}")

    job.set_stage("media")
    imgs = workdir / "images"
    imgs.mkdir(exist_ok=True)
    text = note_md.read_text()
    urls = re.findall(r"!\[\d+\]\((http[^)]+)\)", text)
    job.log(f"图片 {len(urls)} 张，开始下载")
    import urllib.request
    for i, u in enumerate(urls, 1):
        dst = imgs / f"{i:02d}.jpg"
        try:
            req = urllib.request.Request(u, headers={
                "Referer": "https://www.xiaohongshu.com/",
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"})
            dst.write_bytes(urllib.request.urlopen(req, timeout=40).read())
        except Exception as e:
            job.log(f"图片 {i} 失败：{str(e)[:60]}")
    # webp → jpeg
    from PIL import Image
    for f in sorted(imgs.glob("*.jpg")):
        try:
            im = Image.open(f)
            if im.format != "JPEG":
                im.convert("RGB").save(f, "JPEG", quality=88, optimize=True)
        except Exception:
            pass
    run_stream([sys.executable, CROP, imgs, workdir / "photos"], job)

    ocr_lines = []
    if not ensure_ocr():
        raise RuntimeError("OCR 不可用：缺少 swiftc 或 ocr.swift")
    for f in sorted(imgs.glob("*.jpg")):
        try:
            r = subprocess.run([str(OCR_BIN), str(f)], capture_output=True, text=True, timeout=120)
            t = (r.stdout or "").strip()
            if t:
                ocr_lines.append(f"【第 {f.stem} 页】\n{t}")
        except Exception as e:
            job.log(f"OCR {f.name} 失败：{str(e)[:50]}")
    ocr_text = "\n\n".join(ocr_lines)
    (workdir / "ocr.txt").write_text(ocr_text)
    job.log(f"OCR 完成：{len(ocr_text)} 字")

    job.set_stage("write")
    front = text.split("---")[1] if text.startswith("---") else ""
    title = re.search(r'title:\s*"(.*?)"', front)
    author = re.search(r'author:\s*\n\s*-\s*"?(.*?)"?\s*$', front, re.M)
    photos = sorted((workdir / "photos").glob("*.jpg"))
    photo_list = "\n".join(f"![]({'photos/' + p.name})" for p in photos) or "（无照片）"
    prompt = f"""你在把一篇小红书图文笔记整理成可阅读的文章。

笔记信息：标题《{title.group(1) if title else ''}》，作者 {author.group(1) if author else ''}。
原文正文（可能只有一句话，主要内容在做图片里）：
{(text.split('---')[-1])[:1500]}

图内文字（OCR 提取，按页顺序）：
---
{ocr_text[:20000]}
---

可用的照片（从原图里抠出的真实照片，插在合适位置）：
{photo_list}

{FORMA_T_SPEC}
- 用 `## 章节标题` 分章，每章前面加一行 `> 本章导读：…`
- 关键数字做成表格；并列要点做成编号列表
- 必须把 OCR 文字整理成通顺的文章，不要照抄 OCR 的断行
- 照片插在对应内容的章节里，格式 `![](photos/xxx.jpg)`
- 结尾加 `## 说明`，说明本文由 OCR 提取整理、原帖图片处理方式
"""
    md, usage = llm([{"role": "user", "content": prompt}], max_tokens=16000)
    job.tokens_in += int(usage.get("prompt_tokens") or 0)
    job.tokens_out += int(usage.get("completion_tokens") or 0)
    md = re.sub(r"^```(?:markdown)?\s*", "", md)
    md = re.sub(r"\s*```$", "", md)
    (workdir / "article.md").write_text(md)
    job.log(f"文章完成：{len(md)} 字")

    # 评论附录
    apx = workdir / "apx.md"
    try:
        subprocess.run([sys.executable, COMMENTS, str(note_md), str(apx)],
                       capture_output=True, text=True, timeout=120)
        if apx.exists() and apx.read_text().strip():
            a = apx.read_text().strip().replace("\n>>", "")
            if "## 说明" in md:
                head, tail = md.split("## 说明", 1)
                md = head.rstrip() + "\n\n" + a + "\n\n## 说明" + tail
            else:
                md = md.rstrip() + "\n\n" + a
            (workdir / "article.md").write_text(md)
            job.log("已并入读者讨论附录")
    except Exception as e:
        job.log(f"评论附录跳过：{str(e)[:80]}")

    job.set_stage("build")
    base = workdir
    shutil.copy(imgs / "01.jpg", base / "cover.jpg") if (imgs / "01.jpg").exists() else None
    name = re.sub(r'[\\/:*?"<>|]', "_", (title.group(1) if title else "xhs_note"))[:40]
    run_stream([sys.executable, ARTICLE, workdir / "article.md", "--name", name], job)

    docx = OUT_DIR / f"{name}.docx"
    md_out = OUT_DIR / f"{name}.md"
    job.set_stage("check")
    try:
        r = subprocess.run([sys.executable, CHECK, str(docx), "--min-chars", "600"],
                           capture_output=True, text=True, timeout=120)
        for line in (r.stdout or "").splitlines():
            if line.strip():
                job.log(line)
        if r.returncode != 0:
            job.log("⚠️ 自查未全过（见上），文档仍可下载")
    except Exception as e:
        job.log(f"自查跳过：{str(e)[:80]}")
    job.cost_cny = (job.tokens_in * 0.15 + job.tokens_out * 0.6) / 1e6 * CNY
    job.done({"name": name, "docx": str(docx), "md": str(md_out)})


FORMATO_T_SPEC = FORMAT_SPEC.replace("## 【mm:ss–mm:ss】<章节标题>", "## <章节标题>")


def worker(job):
    try:
        job.status = "running"
        job.save()
        if job.kind == "video":
            pipeline_video(job)
        elif job.kind == "xhs":
            pipeline_xhs(job)
        else:
            raise RuntimeError("不支持的链接类型")
    except Exception as e:
        job.log("❌ " + str(e))
        job.log(traceback.format_exc()[-1200:])
        job.fail(e)


def queue_worker():
    """单线程串行消费队列：批量时按顺序跑，不互相抢 CPU"""
    while True:
        job = JOB_QUEUE.get()
        try:
            worker(job)
        except Exception:
            pass
        finally:
            JOB_QUEUE.task_done()


# ---------------------------------------------------------------- 预设
def load_presets():
    if PRESETS.exists():
        try:
            return json.loads(PRESETS.read_text())
        except Exception:
            return []
    return []


def save_presets(items):
    PRESETS.write_text(json.dumps(items[:20], ensure_ascii=False, indent=1))


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _asset(self, jid, rel):
        """预览用：把输出目录里的图片/文件按相对路径提供出去"""
        try:
            rel = unquote(rel)
            base = OUT_DIR.resolve()
            target = (base / rel).resolve()
            if not str(target).startswith(str(base)) or not target.exists():
                return self._send(404, {"error": "asset not found"})
            ctype = "image/jpeg"
            if target.suffix.lower() == ".png":
                ctype = "image/png"
            elif target.suffix.lower() == ".gif":
                ctype = "image/gif"
            return self._send(200, target.read_bytes(), ctype)
        except Exception as e:
            return self._send(500, {"error": str(e)})

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path in ("/", "/index.html"):
            return self._send(200, (Path(__file__).parent / "index.html").read_bytes(),
                              "text/html; charset=utf-8")
        if path == "/api/events":
            # SSE：前端版本变了就通知刷新
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            f = Path(__file__).parent / "index.html"
            try:
                last = ""
                for _ in range(600):      # 最多挂 20 分钟
                    st = f.stat()
                    v = f"{int(st.st_mtime)}-{st.st_size}"
                    if last and v != last:
                        self.wfile.write(b"event: reload\ndata: " + v.encode() + b"\n\n")
                        self.wfile.flush()
                    last = v
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    time.sleep(2)
            except Exception:
                pass
            return
        if path.startswith("/assets/"):
            f = (Path(__file__).parent / "assets" / os.path.basename(path)).resolve()
            if f.exists():
                ext = f.suffix.lower()
                ct = {".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
                      ".webp": "image/webp", ".gif": "image/gif"}.get(ext, "application/octet-stream")
                return self._send(200, f.read_bytes(), ct)
            return self._send(404, {"error": "asset not found"})
        if path == "/api/version":
            try:
                st = (Path(__file__).parent / "index.html").stat()
                return self._send(200, {"v": f"{int(st.st_mtime)}-{st.st_size}"})
            except Exception:
                return self._send(200, {"v": "0"})
        if path == "/api/presets":
            return self._send(200, load_presets())
        if path == "/api/stats":
            items = []
            for f in JOBS.glob("*.json"):
                try:
                    items.append(json.loads(f.read_text()))
                except Exception:
                    pass
            done = [j for j in items if j.get("status") == "done"]
            return self._send(200, {
                "total": len(items),
                "done": len(done),
                "cost": round(sum(j.get("cost_cny", 0) for j in done), 3),
                "seconds": sum(j.get("elapsed", 0) for j in done),
                "queued": JOB_QUEUE.qsize(),
            })
        if path == "/api/jobs":
            items = []
            for f in sorted(JOBS.glob("*.json"), key=lambda p: -p.stat().st_mtime)[:12]:
                try:
                    d = json.loads(f.read_text())
                except Exception:
                    continue
                j = JOBS_MEM.get(d.get("id"))
                items.append(j.snapshot() if j else d)   # 内存中的更实时
            return self._send(200, items)
        m = re.match(r"^/api/jobs/([\w-]+)$", path)
        if m:
            j = get_job(m.group(1))
            return self._send(200, j.snapshot() if j else {"error": "not found"})
        m = re.match(r"^/api/preview/([\w-]+)$", path)
        if m:
            j = get_job(m.group(1))
            if not j or not j.result.get("md"):
                return self._send(404, {"error": "no preview"})
            p = Path(j.result["md"])
            return self._send(200, p.read_text() if p.exists() else "", "text/plain; charset=utf-8")
        m = re.match(r"^/api/asset/([\w-]+)/(.+)$", path)
        if m:
            return self._asset(m.group(1), m.group(2))
        m = re.match(r"^/api/file/([\w-]+)/(docx|md)$", path)
        if m:
            j = get_job(m.group(1))
            if not j:
                return self._send(404, {"error": "not found"})
            p = Path(j.result.get(m.group(2), ""))
            if not p.exists():
                return self._send(404, {"error": "file missing"})
            data = p.read_bytes()
            fn = quote(p.name)
            return self._send(200, data, "application/octet-stream",
                              {"Content-Disposition": f"attachment; filename*=UTF-8''{fn}"})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        # 上传必须先处理（body 是二进制，不能按 JSON 解析）
        if self.path == "/api/upload":
            from urllib.parse import unquote as _uq
            name = _uq(self.headers.get("X-Filename") or "upload.mp4")
            name = os.path.basename(name) or "upload.mp4"
            dst = UPLOADS / name
            with open(dst, "wb") as f:
                remaining = int(self.headers.get("Content-Length") or 0)
                while remaining > 0:
                    chunk = self.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            jid = uuid.uuid4().hex[:12]
            j = Job(jid, str(dst), "video")
            j.order = int(time.time() * 1000)
            JOBS_MEM[jid] = j
            JOB_QUEUE.put(j)
            return self._send(200, {"id": jid, "name": name, "size": dst.stat().st_size})

        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._send(400, {"error": "bad json"})
        if self.path == "/api/pick-dir":
            # 调 macOS 原生文件夹选择器
            try:
                script = 'POSIX path of (choose folder with prompt "选择保存位置")'
                r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=120)
                p = (r.stdout or "").strip()
                return self._send(200, {"dir": p} if p else {"dir": ""})
            except Exception as e:
                return self._send(200, {"dir": "", "error": str(e)[:100]})

        if self.path == "/api/save":
            j = get_job(body.get("id", ""))
            if not j or not j.result.get("docx"):
                return self._send(400, {"error": "任务未完成"})
            dest = Path(body.get("dir", "")).expanduser()
            if not str(dest) or not body.get("dir"):
                return self._send(400, {"error": "请填写目标目录"})
            try:
                dest.mkdir(parents=True, exist_ok=True)
                saved = []
                for key in ("docx", "md"):
                    src = Path(j.result.get(key, ""))
                    if src.exists():
                        shutil.copy2(src, dest / src.name)
                        saved.append(str(dest / src.name))
                # 连带图片目录
                for sub in OUT_DIR.glob(Path(j.result["md"]).stem + "_*"):
                    if sub.is_dir():
                        tgt = dest / sub.name
                        if tgt.exists():
                            shutil.rmtree(tgt)
                        shutil.copytree(sub, tgt)
                        saved.append(str(tgt))
                return self._send(200, {"saved": saved, "dir": str(dest)})
            except Exception as e:
                return self._send(500, {"error": str(e)[:200]})

        if self.path == "/api/presets":
            items = load_presets()
            d = (body.get("dir") or "").strip()
            if d and d not in items:
                items.insert(0, d)
                save_presets(items)
            return self._send(200, load_presets())

        if self.path == "/api/retry":
            j = get_job(body.get("id", ""))
            if not j:
                return self._send(404, {"error": "任务不存在"})
            j.status = "queued"; j.error = ""; j.ended = None
            j.started = time.time()
            for st in j.steps:
                if st["state"] == "failed":
                    st["state"] = "pending"
            j.log("↻ 已重新排队（从断点继续）")
            JOB_QUEUE.put(j)
            return self._send(200, {"id": j.id})

        if self.path == "/api/jobs":
            urls = [x.strip() for x in (body.get("url") or "").splitlines() if x.strip()]
            if not urls:
                return self._send(400, {"error": "请填写链接"})
            created = []
            for u in urls:
                kind = detect_kind(u)
                jid = uuid.uuid4().hex[:12]
                j = Job(jid, u, kind)
                if kind == "unknown":
                    j.fail("无法识别的链接（支持 B站/YouTube/抖音/小红书/本地文件）")
                    created.append(j.id)
                    continue
                j.order = int(time.time() * 1000)
                JOBS_MEM[jid] = j
                JOB_QUEUE.put(j)
                created.append(j.id)
            return self._send(200, {"ids": created})
        return self._send(404, {"error": "not found"})


def resume_orphans():
    """服务重启后，把"卡在 running/queued"的任务自动续跑（有断点就跳过已完成阶段）"""
    n = 0
    for f in sorted(JOBS.glob("*.json")):
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        if d.get("status") not in ("running", "queued"):   # paused 不自动续跑
            continue
        j = get_job(d["id"])
        if not j:
            continue
        j.log("↻ 服务重启，任务自动续跑（已完成的阶段会跳过）")
        j.status = "queued"; j.error = ""; j.ended = None
        j.started = time.time()
        with j.lock:
            for st in j.steps:
                if st["state"] == "running":
                    st["state"] = "pending"
        JOB_QUEUE.put(j)
        j.save()
        n += 1
    if n:
        print(f"已重新排队 {n} 个中断的任务")


def watch_parent():
    """APP 被关掉后，子进程会变成孤儿 —— 父进程一死就退出"""
    parent = os.getppid()
    while True:
        time.sleep(2)
        if os.getppid() != parent or os.getppid() == 1:
            os._exit(0)


def main():
    # 只在 APP 里启用（APP 会设 STUDIO_PARENT_WATCH=1）；命令行 nohup 启动时不启用
    if os.environ.get("STUDIO_PARENT_WATCH") == "1":
        threading.Thread(target=watch_parent, daemon=True).start()
    # 清掉上次被强杀时遗留的 whisper 子进程，避免和新任务抢 CPU
    try:
        subprocess.run(["pkill", "-x", "whisper-cli"], capture_output=True, timeout=10)
    except Exception:
        pass
    resume_orphans()
    threading.Thread(target=queue_worker, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"video-studio → http://127.0.0.1:{PORT}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
