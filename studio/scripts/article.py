#!/usr/bin/env python3
"""
article.py — 图文文章 → docx + md
输入 article.md（## 分章，![]() 插图），输出带封面/目录/编号的文档。
"""
import argparse
import re
from datetime import datetime
from pathlib import Path


def parse(md_text):
    lines = md_text.splitlines()
    doc = {"title": "", "meta": [], "intro": [], "chapters": [], "outro": []}
    cur = None
    for ln in lines:
        s = ln.rstrip()
        if s.startswith("# ") and not doc["title"]:
            doc["title"] = s[2:].strip()
            continue
        if s.startswith("> ") and cur is None:
            doc["meta"].append(s[2:].strip())
            continue
        m = re.match(r"^##\s+(.+)$", s)
        if m:
            cur = {"title": m.group(1).strip(), "body": []}
            doc["chapters"].append(cur)
            continue
        if cur is None:
            doc["intro"].append(s)
        else:
            cur["body"].append(s)
    # "说明/后记/备注" 不算正文章节，移到 outro
    keep = []
    for ch in doc["chapters"]:
        if ch["title"].strip() in ("说明", "后记", "备注", "注"):
            doc["outro"].extend([x for x in ch["body"] if x.strip()])
        else:
            keep.append(ch)
    doc["chapters"] = keep
    return doc



def set_style_font(style, size=None, bold=None, color=None, latin="PingFang SC", ea="PingFang SC"):
    """同时设置西文与中文字体（关键：w:eastAsia 不设就会回退到系统默认）"""
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    style.font.name = latin
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:ascii"), latin)
    rFonts.set(qn("w:hAnsi"), latin)
    rFonts.set(qn("w:eastAsia"), ea)
    rFonts.set(qn("w:cs"), latin)
    if size:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    if color:
        style.font.color.rgb = RGBColor(*color)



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


def fix_defaults(D):
    """显式设定文档默认字体（去掉对主题字体的依赖）"""
    from docx.oxml.ns import qn
    styles_el = D.styles.element
    rPrDefault = styles_el.find(qn("w:docDefaults") + "/" + qn("w:rPrDefault"))
    if rPrDefault is None:
        return
    rPr = rPrDefault.find(qn("w:rPr"))
    if rPr is None:
        return
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = rPr.makeelement(qn("w:rFonts"), {})
        rPr.insert(0, rFonts)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rFonts.get(qn(attr)) is not None:
            del rFonts.attrib[qn(attr)]
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rFonts.set(qn(attr), "PingFang SC")



def _num_ids(D):
    """找出文档里可用的（十进制）与（项目符号）numId"""
    from docx.oxml.ns import qn
    try:
        numbering = D.part.numbering_part.element
    except Exception:
        return (None, None)
    dec = bul = None
    for num in numbering.findall(qn("w:num")):
        aid = num.find(qn("w:abstractNumId"))
        if aid is None:
            continue
        abstract = numbering.find(f'{qn("w:abstractNum")}[@{qn("w:abstractNumId")}="{aid.get(qn("w:val"))}"]')
        if abstract is None:
            continue
        lvl0 = abstract.find(f'{qn("w:lvl")}[@{qn("w:ilvl")}="0"]')
        fmt = lvl0.find(qn("w:numFmt")) if lvl0 is not None else None
        f = fmt.get(qn("w:val")) if fmt is not None else None
        nid = num.get(qn("w:numId"))
        if f == "decimal" and dec is None:
            dec = nid
        elif f == "bullet" and bul is None:
            bul = nid
    return (dec, bul)


def apply_num(par, num_id):
    """给段落插入 numPr（否则 Word 里看不到编号/项目符号）"""
    from docx.oxml.ns import qn
    if not num_id:
        return
    pPr = par._p.get_or_add_pPr()
    if pPr.find(qn("w:numPr")) is not None:
        return
    numPr = pPr.makeelement(qn("w:numPr"), {})
    ilvl = numPr.makeelement(qn("w:ilvl"), {}); ilvl.set(qn("w:val"), "0")
    nid = numPr.makeelement(qn("w:numId"), {}); nid.set(qn("w:val"), str(num_id))
    numPr.append(ilvl); numPr.append(nid)
    pPr.append(numPr)

def add_table(D, rows, size=10):
    """渲染 markdown 表格（第一行表头）"""
    from docx.shared import Pt, RGBColor
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    if not rows:
        return
    ncol = len(rows[0])
    t = D.add_table(rows=len(rows), cols=ncol)
    t.style = "Table Grid"
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row[:ncol]):
            cell = t.cell(ri, ci)
            cell.text = ""
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            rich(p, val, bold=(ri == 0), size=size)
            if ri == 0:
                shd = OxmlElement("w:shd")
                shd.set(qn("w:fill"), "F2F2F2")
                cell._tc.get_or_add_tcPr().append(shd)
    D.add_paragraph()


def parse_table(lines, i):
    """从第 i 行开始解析表格，返回 (rows, next_index)"""
    rows = []
    while i < len(lines):
        s = lines[i].strip()
        if not s.startswith("|"):
            break
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(set(c) <= set("-: ") and c for c in cells):
            i += 1
            continue
        rows.append(cells)
        i += 1
    return rows, i

def rich(par, text, italic=False, size=None, color=None, bold=False):
    from docx.shared import Pt, RGBColor
    for i, seg in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
        if not seg:
            continue
        r = par.add_run(seg)
        if bold or i % 2 == 1:
            r.bold = True
        if italic:
            r.italic = True
        if size:
            apply_size(r, size)
        if color:
            r.font.color.rgb = RGBColor(*color)


def bottom_border(par, color="D9D9D9", sz=6):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    pPr = par._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    b = OxmlElement("w:bottom")
    b.set(qn("w:val"), "single"); b.set(qn("w:sz"), str(sz))
    b.set(qn("w:space"), "4"); b.set(qn("w:color"), color)
    bdr.append(b); pPr.append(bdr)


def bookmark(par, name, bid):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    st = OxmlElement("w:bookmarkStart"); st.set(qn("w:id"), str(bid)); st.set(qn("w:name"), name)
    en = OxmlElement("w:bookmarkEnd"); en.set(qn("w:id"), str(bid))
    par._p.insert(0, st); par._p.append(en)


def internal_link(par, anchor, text, size=10.5, bold=False, color=(0x1A, 0x1A, 0x1A)):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    hl = OxmlElement("w:hyperlink"); hl.set(qn("w:anchor"), anchor)
    r = OxmlElement("w:r"); rPr = OxmlElement("w:rPr")
    c = OxmlElement("w:color"); c.set(qn("w:val"), f"{color[0]:02X}{color[1]:02X}{color[2]:02X}"); rPr.append(c)
    sz = OxmlElement("w:sz"); sz.set(qn("w:val"), str(int(size * 2))); rPr.append(sz)
    szCs = OxmlElement("w:szCs"); szCs.set(qn("w:val"), str(int(size * 2))); rPr.append(szCs)
    if bold:
        rPr.append(OxmlElement("w:b"))
    r.append(rPr)
    t = OxmlElement("w:t"); t.text = text; t.set(qn("xml:space"), "preserve"); r.append(t)
    hl.append(r); par._p.append(hl)


def page_numbers(D):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    p = D.sections[0].footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    fld = OxmlElement("w:fldSimple"); fld.set(qn("w:instr"), "PAGE")
    run._r.addnext(fld)


def build(doc, out_docx, base_dir):
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from PIL import Image

    D = Document()
    fix_defaults(D)
    st = D.styles["Normal"]
    set_style_font(st, size=10.5, bold=False, color=(0x22, 0x22, 0x22))
    st.paragraph_format.line_spacing = 1.5
    st.paragraph_format.space_after = Pt(8)

    # 标题样式也统一字体，避免 WPS 里回退成宋体/等线
    for name, sz in (("Heading 1", 17), ("Heading 2", 13), ("Heading 3", 12)):
        try:
            hs = D.styles[name]
            set_style_font(hs, size=sz, bold=True, color=(0x1A, 0x1A, 0x1A))
        except KeyError:
            pass

    # 封面
    for _ in range(3):
        D.add_paragraph()
    tp = D.add_paragraph(); tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = tp.add_run(doc["title"]); r.bold = True; apply_size(r, 22)
    sp = D.add_paragraph(); sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = sp.add_run("图文笔记 · 精编"); apply_size(sr, 10.5); sr.font.color.rgb = RGBColor(0x88, 0x88, 0x88)

    D.add_paragraph()
    for m in doc["meta"]:
        p = D.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pr = p.add_run(m); apply_size(pr, 9); pr.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    D.add_page_break()

    # 目录
    h = D.add_paragraph(); hr = h.add_run("目 录"); hr.bold = True; apply_size(hr, 15)
    bottom_border(h, "DDDDDD", 8)
    D.add_paragraph()
    for i, ch in enumerate(doc["chapters"], 1):
        p = D.add_paragraph(); p.paragraph_format.space_before = Pt(4)
        internal_link(p, f"ch{i}", f"{i:02d}  {ch['title']}", size=10.5, bold=True)
    D.add_page_break()

    # 导读
    if any(x.strip() for x in doc["intro"]):
        hh = D.add_paragraph(); hhr = hh.add_run("笔记原文"); hhr.bold = True; apply_size(hhr, 13)
        bottom_border(hh, "DDDDDD", 6)
        D.add_paragraph()
        for ln in doc["intro"]:
            if not ln.strip():
                continue
            m = re.match(r"^!\[[^\]]*\]\(([^)]+)\)$", ln.strip())
            if m:
                path = (base_dir / m.group(1)).resolve()
                if path.exists():
                    w, hgt = Image.open(path).size
                    if hgt > w * 1.15:
                        D.add_picture(str(path), height=Cm(15.5))
                    else:
                        D.add_picture(str(path), width=Cm(14.5))
                    D.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                continue
            rich(D.add_paragraph(), ln.strip())

    # 正文
    img_no = 0
    num_decimal, num_bullet = _num_ids(D)
    for i, ch in enumerate(doc["chapters"], 1):
        hp = D.add_heading("", level=1)
        hp.paragraph_format.space_before = Pt(16)
        bookmark(hp, f"ch{i}", 100 + i)
        nr = hp.add_run(f"{i:02d}  ")
        nr.font.color.rgb = RGBColor(0xBB, 0xBB, 0xBB)
        tr = hp.add_run(ch["title"])
        bottom_border(hp, "CCCCCC", 10)

        body = ch["body"]
        bi = 0
        while bi < len(body):
            s = body[bi].strip()
            bi += 1
            if not s:
                continue
            # 图片
            m = re.match(r"^!\[[^\]]*\]\(([^)]+)\)$", s)
            if m:
                img_no += 1
                path = (base_dir / m.group(1)).resolve()
                if path.exists():
                    w, hgt = Image.open(path).size
                    if hgt > w * 1.15:
                        D.add_picture(str(path), height=Cm(17.5))
                    else:
                        D.add_picture(str(path), width=Cm(14.5))
                    D.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                    cap = D.add_paragraph(); cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    cr = cap.add_run(f"图 {img_no}"); apply_size(cr, 9)
                    cr.font.color.rgb = RGBColor(0xAA, 0xAA, 0xAA)
                continue
            # 表格
            if s.startswith("|"):
                rows, bi = parse_table(body, bi - 1)
                add_table(D, rows)
                continue
            # 章导读（引用块）
            if s.startswith("> "):
                q = D.add_paragraph()
                q.paragraph_format.left_indent = Cm(0.6)
                q.paragraph_format.space_before = Pt(4)
                q.paragraph_format.space_after = Pt(10)
                rich(q, s[2:].strip(), italic=True, size=10, color=(0x66, 0x66, 0x66))
                bottom_border(q, "E0E0E0", 4)
                continue
            # 列表
            if s.startswith("- "):
                bp = D.add_paragraph(style="List Bullet")
                rich(bp, s[2:])
                apply_num(bp, num_bullet)
                continue
            if re.match(r"^\d+\.\s", s):
                np_ = D.add_paragraph(style="List Number")
                rich(np_, re.sub(r"^\d+\.\s*", "", s))
                apply_num(np_, num_decimal)
                continue
            rich(D.add_paragraph(), s)

        if i < len(doc["chapters"]):
            D.add_page_break()

    # 说明
    if any(x.strip() for x in doc["outro"]):
        num_bullet2 = _num_ids(D)[1]
        D.add_page_break()
        oh = D.add_paragraph(); ohr = oh.add_run("说明"); ohr.bold = True; apply_size(ohr, 13)
        bottom_border(oh, "DDDDDD", 6)
        D.add_paragraph()
        for ln in doc["outro"]:
            t = ln.strip()
            if not t:
                continue
            if t.startswith("- "):
                bp = D.add_paragraph(style="List Bullet")
                rich(bp, t[2:], size=9, color=(0x77, 0x77, 0x77))
                apply_num(bp, num_bullet2)
            else:
                rich(D.add_paragraph(), t, size=9, color=(0x77, 0x77, 0x77))

    page_numbers(D)
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    D.save(str(out_docx))


def build_md(doc, out_md, img_rel):
    L = [f"# {doc['title']}\n"]
    for m in doc["meta"]:
        L.append(f"> {m}  ")
    L.append("")
    if doc["chapters"]:
        L.append("## 目录\n")
        for i, ch in enumerate(doc["chapters"], 1):
            L.append(f"{i}. [{ch['title']}](#ch{i})")
        L.append("")
    for ln in doc["intro"]:
        if ln.strip():
            L.append(ln.strip())
    for i, ch in enumerate(doc["chapters"], 1):
        L.append("")
        L.append(f'<a id="ch{i}"></a>')
        L.append("")
        L.append(f"## {i}. {ch['title']}")
        L.append("")
        for ln in ch["body"]:
            s = ln.strip()
            if not s:
                continue
            m = re.match(r"^!\[[^\]]*\]\(([^)]+)\)$", s)
            if m:
                L.append(f"![]({img_rel}/{Path(m.group(1)).name})")
                L.append("")
            else:
                L.append(s)
        L.append("")
        L.append("[↑ 返回目录](#目录)")
    if any(x.strip() for x in doc["outro"]):
        L.append("")
        L.append("---")
        L.append("")
        for ln in doc["outro"]:
            if ln.strip():
                L.append(f"> {ln.strip()}")
    out_md.write_text("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("md")
    ap.add_argument("--name", required=True)
    ap.add_argument("--output", default="~/Documents/video-digests")
    a = ap.parse_args()
    src = Path(a.md).expanduser().resolve()
    doc = parse(src.read_text())
    out = Path(a.output).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    docx_p = out / f"{a.name}.docx"
    md_p = out / f"{a.name}.md"
    img_dir = out / f"{a.name}_images"
    img_dir.mkdir(exist_ok=True)
    for ln in (l for ch in doc["chapters"] for l in ch["body"]):
        m = re.match(r"^!\[[^\]]*\]\(([^)]+)\)$", ln.strip())
        if m:
            p = (src.parent / m.group(1)).resolve()
            if p.exists():
                (img_dir / p.name).write_bytes(p.read_bytes())
    build(doc, docx_p, src.parent)
    build_md(doc, md_p, img_dir.name)
    print(f"✅ docx: {docx_p}")
    print(f"✅ md  : {md_p}")
    print(f"   图  : {img_dir}")


if __name__ == "__main__":
    main()
