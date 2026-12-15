# 排版规格（跨软件一致性）

WPS 与腾讯文档对同一 docx 渲染不同，根因有两条，必须同时满足：

## 1. 字号必须写两遍

Word 规范里 `w:sz` 管西文、`w:szCs` 管复杂脚本。**只写 `sz` 不写 `szCs`，WPS 会用默认值渲染，看起来字号忽大忽小**；腾讯文档不认 `szCs`，反而看着整齐。

```python
run.font.size = Pt(10.5)
rPr = run._r.get_or_add_rPr()
szCs = rPr.find(qn("w:szCs")) or OxmlElement("w:szCs")
szCs.set(qn("w:val"), "21")     # 10.5 * 2
```

## 2. 文档默认字体必须显式指定

python-docx 的模板里 `docDefaults` 只留了 `eastAsia="en-US"`，主题字体是 Calibri/Cambria——**都没有中文字形**。必须改成：

```python
rFonts.set(qn("w:ascii"), "PingFang SC")
rFonts.set(qn("w:hAnsi"), "PingFang SC")
rFonts.set(qn("w:eastAsia"), "PingFang SC")
rFonts.set(qn("w:cs"), "PingFang SC")
```

## 3. 字号档位 ≤ 6

固定五档，不要临时加：

| 用途 | 字号 |
|---|---|
| 封面标题 | 22 |
| 目录标题 | 15 |
| 二级标题（笔记原文/说明） | 13 |
| 正文 · 目录条目 · 副标题 · 章导读 | 10.5 |
| 元信息 · 图注 · 说明正文 | 9 |

## 4. 结构模板

```
封面（标题 22 / 副标题 / 元信息 9）
目录（书签 + 内部超链接，点击可跳，不需要"更新域"）
笔记原文 / 导读
01  章标题   ← Heading 1，编号浅灰
    本章导读：……（斜体 10.5 灰 + 底部浅线）
    正文段落（10.5，行距 1.5，段后 8pt）
    表格（Table Grid，表头浅灰底 F2F2F2，字号 10）
    编号列表（必须写 w:numPr，否则 Word 不显示编号）
    图片（横图限宽 14.5cm；竖图限高 18.5cm）+ 图注「图 N」
02  …
读者讨论
延伸讨论（可选，多来源时标注来源）
说明（9pt 灰，项目符号）
页脚居中页码
```

## 5. 列表要写 numPr

只套 `List Number` 样式不够——Word 里不显示编号。必须：

```python
numPr = pPr.makeelement(qn("w:numPr"), {})
ilvl = numPr.makeelement(qn("w:ilvl"), {}); ilvl.set(qn("w:val"), "0")
numId = numPr.makeelement(qn("w:numId"), {}); numId.set(qn("w:val"), str(N))
```

## 6. 图片规则

- 横图限宽 14.5cm，竖图（高宽比 >1.15）限高 18.5cm，避免超页
- docx 里 GIF 不会动 → 连续帧用 3×2 拼图，GIF 只给 md
- 缩到最长边 1200px、JPEG q82，控制体积

## 7. 验证方法

```bash
python3 scripts/check_doc.py <docx>
```

或直接看 XML：

```bash
python3 -c "
import zipfile,re
x=zipfile.ZipFile('a.docx').read('word/document.xml').decode()
runs=re.findall(r'<w:r>.*?</w:r>',x,re.S)
print('缺 szCs:', len([r for r in runs if '<w:sz ' in r and '<w:szCs' not in r]))
print('字号档:', sorted({int(v)/2 for v in re.findall(r'<w:sz w:val=\"(\d+)\"',x)}))
"
```
