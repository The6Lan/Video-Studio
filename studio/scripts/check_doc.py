#!/usr/bin/env python3
"""
check_doc.py — 交付前自查

用法:
    python3 check_doc.py <docx> [--min-chars N] [--expect-images N] [--forbid 词1,词2]

检查项:
  1. 结构：有没有封面/目录/章节；章数是否过少
  2. 体量：正文字数是否与时长匹配（避免"漏了一大半"）
  3. 图片：数量是否达标
  4. 字体：w:sz 与 w:szCs 是否成对；字号档位是否过多（跨软件渲染不一致的根源）
  5. 表格：是否有表头、是否为空
  6. 串台：是否混入了别的视频/笔记的内容（--forbid 关键词）
  7. 体积：是否超过 5MB
返回码：0 全过；1 有 FAIL；2 有 WARN 但无 FAIL
"""
import argparse
import re
import sys
import zipfile
from pathlib import Path


def load(docx):
    z = zipfile.ZipFile(docx)
    return z.read("word/document.xml").decode("utf-8"), z


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("docx")
    ap.add_argument("--min-chars", type=int, default=800, help="正文字数下限")
    ap.add_argument("--expect-images", type=int, default=1)
    ap.add_argument("--forbid", default="", help="不该出现的词（逗号分隔），用于查串台")
    a = ap.parse_args()

    path = Path(a.docx).expanduser()
    if not path.exists():
        print(f"❌ 文件不存在: {path}")
        return 1

    from docx import Document
    d = Document(str(path))
    xml, z = load(path)

    fails, warns, oks = [], [], []

    # 1. 结构
    h1 = [p.text for p in d.paragraphs if p.style.name == "Heading 1"]
    toc_like = [p for p in d.paragraphs if p.text.strip().startswith("目") and "录" in p.text]
    if len(h1) >= 2:
        oks.append(f"章节数 {len(h1)}")
    else:
        fails.append(f"章节数只有 {len(h1)}，疑似结构缺失")
    if toc_like:
        oks.append("有目录")
    else:
        warns.append("没找到目录标题")

    # 2. 体量
    body = [p.text for p in d.paragraphs if p.style.name.startswith(("Normal", "List"))]
    chars = sum(len(re.sub(r"\s", "", t)) for t in body)
    if chars >= a.min_chars:
        oks.append(f"正文 {chars} 字")
    else:
        fails.append(f"正文只有 {chars} 字（下限 {a.min_chars}），可能漏内容")

    # 3. 图片
    n_img = len(d.inline_shapes)
    if n_img >= a.expect_images:
        oks.append(f"图片 {n_img} 张")
    else:
        fails.append(f"图片只有 {n_img} 张（预期 ≥{a.expect_images}）")

    # 4. 字体：sz / szCs 配对 + 档位数量
    runs = re.findall(r"<w:r>.*?</w:r>", xml, re.S)
    miss = [r for r in runs if "<w:sz " in r and "<w:szCs" not in r]
    if miss:
        fails.append(f"{len(miss)} 个 run 缺 w:szCs（WPS 会渲染成别的字号）")
    else:
        oks.append(f"字号设置完整（{len(runs)} 个 run）")
    sizes = sorted({int(x) / 2 for x in re.findall(r'<w:sz w:val="(\d+)"', xml)})
    if len(sizes) <= 6:
        oks.append(f"字号档位 {len(sizes)} 档: {sizes}")
    else:
        warns.append(f"字号档位偏多（{len(sizes)} 档）: {sizes}")

    # 5. 表格
    if d.tables:
        empty = [i for i, t in enumerate(d.tables, 1)
                 if not any(c.text.strip() for r in t.rows for c in r.cells)]
        if empty:
            fails.append(f"空表格: {empty}")
        else:
            oks.append(f"表格 {len(d.tables)} 个，均有内容")
    else:
        warns.append("没有表格（纯文字内容可忽略）")

    # 6. 串台
    if a.forbid:
        full = "\n".join(p.text for p in d.paragraphs)
        hit = [w.strip() for w in a.forbid.split(",") if w.strip() and w.strip() in full]
        if hit:
            fails.append(f"疑似串台，出现不该有的词: {hit}")
        else:
            oks.append("未发现串台关键词")

    # 7. 体积
    mb = path.stat().st_size / 1e6
    if mb <= 5:
        oks.append(f"体积 {mb:.1f}MB")
    else:
        warns.append(f"体积 {mb:.1f}MB，超过 5MB 建议压缩图片")

    print(f"\n📄 {path.name}\n")
    for x in oks:
        print(f"  ✅ {x}")
    for x in warns:
        print(f"  ⚠️  {x}")
    for x in fails:
        print(f"  ❌ {x}")
    print()
    if fails:
        print(f"结论：不通过（{len(fails)} 项失败，{len(warns)} 项警告）")
        return 1
    if warns:
        print(f"结论：通过，但有 {len(warns)} 项警告")
        return 2
    print("结论：全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
