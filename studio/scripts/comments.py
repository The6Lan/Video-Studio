#!/usr/bin/env python3
"""
comments.py — 从小红书笔记 markdown 里提取"有价值的评论"，生成附录章节

判定规则（按用户确认）：
- 排除：少于 20 字、纯表情/纯寒暄、广告引流、纯艾特
- 纳入：技术相关 / 篇幅够长（>=80 字）/ 楼主有实质回复
- 楼主回复只在有实质内容时保留（纯表情、哈哈哈不带）
"""
import re
import sys
from pathlib import Path

AUTHOR = ''
TECH = ['发球', '上旋', '平击', '转速', '球拍', '挥重', '球线', '磅', '落点', '转体',
        '拍面', '能量', '动能', '摩擦', '技术', '动作', '击球', '重心', '概率', '数据',
        '模型', '统计', '落地', '弹跳', '接发', '一发', '二发']
GREET = ['太专业', '学习了', '学到了', '牛', '赞', '先赞', '支持', '不错', '好文',
         '受益匪浅', '涨知识', '感谢分享', '收藏了', 'mark', '顶']
AD = ['加v', '加微信', '私信', '课程', '报名', '优惠', '链接', '代购', '出售', '招代理']


def clean_emoji(t):
    return re.sub(r'\[[^\]]{1,8}R?\]', '', t)          # 去掉 [偷笑R] 这类


def is_emoji_only(t):
    s = clean_emoji(t)
    s = re.sub(r'[\s\W_]+', '', s)
    return len(s) < 4


def substantive_reply(t):
    s = clean_emoji(t).strip()
    if len(re.sub(r'\W', '', s)) < 8:
        return False
    if re.fullmatch(r'[哈嘿呵嗯哦啊好]+', s):
        return False
    return True


def parse_comments(md_text):
    if '## 评论' not in md_text:
        return []
    sec = md_text.split('## 评论', 1)[1]
    out = []
    cur = None
    buf = []
    in_reply = False

    def flush():
        if cur is not None and buf:
            cur["text"] = (cur["text"] + "\n" + "\n".join(buf)).strip()
            buf.clear()

    for line in sec.splitlines():
        line = line.strip()
        m = re.match(r'^> \*\*(.+?)\*\*（(\d+) 赞）：(.*)$', line)
        if m:
            flush()
            cur = {"author": m.group(1).strip(), "likes": int(m.group(2)),
                   "text": m.group(3).strip(), "reply": ""}
            out.append(cur)
            in_reply = False
            continue
        m2 = re.match(r'^>> \*\*(.+?)\*\*：(.*)$', line)
        if m2 and cur is not None:
            flush()
            cur["reply"] = m2.group(2).strip()
            cur["reply_by"] = m2.group(1).strip()
            in_reply = True
            continue
        if line == ">" or line == "":
            continue
        # 续行：属于当前评论（多行正文）或楼主回复
        if cur is not None:
            if in_reply:
                cur["reply"] = (cur["reply"] + "\n" + line).strip()
            else:
                buf.append(line)
    flush()
    return out


def score(c):
    text = clean_emoji(c["text"]).strip()
    n = len(text)
    if n < 20:
        return -1
    if is_emoji_only(text):
        return -1
    if any(a in text.lower() for a in AD):
        return -1
    if any(text.startswith(g) for g in GREET) and n < 40:
        return -1
    if re.fullmatch(r'@\S+.*', text) and n < 40:
        return -1

    tech = sum(1 for k in TECH if k in text)
    reason = len(re.findall(r'因为|所以|其实|如果|但是|不过|也就是|说明|假设|模型|计算', text))
    s = min(n / 40, 5) + min(tech, 4) * 0.8 + min(reason, 4) * 0.7
    if substantive_reply(c.get("reply", "")):
        s += 2
    s += min(c["likes"], 5) * 0.2
    return s


def to_markdown(items, min_score=3.0, title="读者讨论", note=None):
    kept = [c for c in items if score(c) >= min_score]
    kept.sort(key=lambda c: -score(c))
    if not kept:
        return ""
    L = [f"## {title}", ""]
    if note:
        L.append(f"> {note}")
        L.append("")
    else:
        L.append("> 本章收录原帖评论区中与技术相关的讨论，按内容质量排序，未按点赞数排序。")
        L.append("")
    for c in kept:
        head = f"**{c['author']}**" + (f"（{c['likes']} 赞）" if c["likes"] else "")
        L.append(head)
        L.append("")
        L.append(clean_emoji(c["text"]).strip())
        L.append("")
        if substantive_reply(c.get("reply", "")):
            who = c.get("reply_by", "")
            label = "楼主回复" if (AUTHOR and who == AUTHOR) else f"回复（{who}）"
            L.append(f"> {label}：{clean_emoji(c['reply']).strip()}")
            L.append("")
    return "\n".join(L)


def main():
    global AUTHOR
    src = Path(sys.argv[1]).expanduser()
    head = src.read_text().split('---')
    if len(head) > 2:
        m = re.search(r'author:\s*\n\s*-\s*(.+)', head[1])
        if m:
            AUTHOR = m.group(1).strip().strip('"').strip("'")
    items = parse_comments(src.read_text())
    md = to_markdown(items)
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(md)
        kept = md.count('\n**') if md else 0
        print(f"解析 {len(items)} 条，收录 {kept} 条 → {sys.argv[2]}")
    else:
        print(md)


if __name__ == "__main__":
    main()
