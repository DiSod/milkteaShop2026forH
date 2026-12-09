"""把 v2.0 的 Markdown 提交件转成 DOCX（pandoc + python-docx 后处理）。

做法：
1) 用 pandoc 自带的 reference.docx 做底，改掉正文字体/字号/行距与标题字号（含 eastAsia 中文字体）；
2) pandoc 逐个转换，--resource-path 指向 v1.0 目录，让 16 张图真正嵌进去；
3) python-docx 后处理：页边距、图片限宽到版心、表格加网格线并让表头行跨页重复。
"""

import pathlib
import subprocess
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BASE = pathlib.Path("weeks/submissions/v2.0")
OUT = BASE / "docx"
PANDOC = r"D:\PROGARMMING\python-anaconda\Scripts\pandoc.exe"
WORK = pathlib.Path("harness/logs")

FILES = [
    ("report.md", "阶段报告-v2.0.docx"),
    ("README.md", "提交说明-v2.0.docx"),
    ("ai-log.md", "AI使用记录-v2.0.docx"),
    ("contributions.md", "组内分工-v2.0.docx"),
]

CJK = "微软雅黑"
BODY_PT = 10.5
PAGE_W_CM = 21.0
MARGIN_CM = 2.2
USABLE_CM = PAGE_W_CM - MARGIN_CM * 2  # 16.6


def set_east_asian(style_or_run, name=CJK):
    el = style_or_run.element
    rpr = el.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)


def get_style(doc, name):
    """按显示名找样式 —— 不依赖 python-docx 的内置名翻译表。"""
    for st in doc.styles:
        if st.name == name:
            return st
    raise KeyError(name)


def find_table_style(doc, *candidates):
    names = {st.name for st in doc.styles}
    for c in candidates:
        if c in names:
            return c
    return None


def build_reference() -> pathlib.Path:
    ref = WORK / "ref-default.docx"
    with open(ref, "wb") as fh:
        subprocess.run([PANDOC, "--print-default-data-file", "reference.docx"],
                       stdout=fh, check=True)

    doc = Document(str(ref))
    styles = doc.styles

    normal = get_style(doc, "Normal")
    normal.font.name = CJK
    normal.font.size = Pt(BODY_PT)
    normal.paragraph_format.line_spacing = 1.35
    normal.paragraph_format.space_after = Pt(4)
    set_east_asian(normal)

    for name, size, before, after in [
        ("Heading 1", 17, 16, 8),
        ("Heading 2", 13.5, 13, 6),
        ("Heading 3", 12, 10, 5),
        ("Heading 4", 11, 8, 4),
    ]:
        st = get_style(doc, name)
        st.font.name = CJK
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = RGBColor(0x14, 0x20, 0x1B)
        st.paragraph_format.space_before = Pt(before)
        st.paragraph_format.space_after = Pt(after)
        st.paragraph_format.line_spacing = 1.25
        set_east_asian(st)

    # 题注（pandoc 把图片的 alt/title 放在下一个段落？这里给 Caption/Image 统一小一号）
    for name in ("Caption", "Image Caption"):
        if name in [s.name for s in styles]:
            st = get_style(doc, name)
            st.font.size = Pt(9)
            st.font.color.rgb = RGBColor(0x43, 0x56, 0x4D)
            set_east_asian(st)

    ref2 = WORK / "ref-cn.docx"
    doc.save(str(ref2))
    return ref2


def fix_table_grid(table, total_twips):
    """pandoc 2.10 的表格没有 w:tblGrid，列宽缺失会让表格塌掉。这里按等宽重建。"""
    from docx.oxml import OxmlElement

    tbl = table._tbl
    ncols = len(table.rows[0].cells) if len(table.rows) else 0
    if not ncols:
        return 0

    grid = tbl.find(qn("w:tblGrid"))
    if grid is None:
        grid = OxmlElement("w:tblGrid")
        tbl.insert(1, grid)  # 紧跟 tblPr
    for gc in list(grid):
        grid.remove(gc)
    # 按每列的平均字符数分配宽度：中文按 2 个字宽算，最少给 0.55 份
    weights = []
    for ci in range(ncols):
        lens = []
        for row in table.rows:
            cells = row.cells
            if ci < len(cells):
                txt = cells[ci].text.strip()
                lens.append(sum(2 if ord(ch) > 127 else 1 for ch in txt))
        avg = sum(lens) / len(lens) if lens else 8
        weights.append(max(avg, 6))

    # 首列至少和其他列一样宽（它通常是指标名）
    weights[0] = max(weights[0], max(weights))
    total_w = sum(weights)
    widths = [max(int(total_twips * w / total_w), 700) for w in weights]
    diff = total_twips - sum(widths)
    widths[-1] += diff

    for w in widths:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w))
        grid.append(gc)

    tbl_pr = tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(total_twips))
    tbl_w.set(qn("w:type"), "dxa")

    layout = tbl_pr.find(qn("w:tblLayout"))
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        tbl_pr.append(layout)
    layout.set(qn("w:type"), "fixed")

    for row in table.rows:
        cells = row.cells
        for ci, cell in enumerate(cells):
            if ci >= len(widths):
                break
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_w = tc_pr.find(qn("w:tcW"))
            if tc_w is None:
                tc_w = OxmlElement("w:tcW")
                tc_pr.append(tc_w)
            tc_w.set(qn("w:w"), str(widths[ci]))
            tc_w.set(qn("w:type"), "dxa")
    return ncols


def postprocess(path: pathlib.Path) -> dict:
    doc = Document(str(path))

    for section in doc.sections:
        section.page_width = Cm(21.0)      # A4
        section.page_height = Cm(29.7)
        section.left_margin = Cm(MARGIN_CM)
        section.right_margin = Cm(MARGIN_CM)
        section.top_margin = Cm(2.0)
        section.bottom_margin = Cm(2.0)

    max_w = Cm(USABLE_CM)
    scaled = 0
    for shape in doc.inline_shapes:
        if shape.width and shape.width > max_w:
            ratio = max_w / shape.width
            shape.width = int(shape.width * ratio)
            shape.height = int(shape.height * ratio)
            scaled += 1
    for para in doc.paragraphs:
        if para._p.findall(".//" + qn("w:drawing")):
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER

    total_twips = int(USABLE_CM / 2.54 * 1440)
    tables = 0
    for table in doc.tables:
        tables += 1
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        _ts = find_table_style(doc, "Table Grid", "Table")
        if _ts:
            table.style = _ts
        table.autofit = False
        fix_table_grid(table, total_twips)
        # 表头行加粗 + 跨页重复
        if len(table.rows):
            tr = table.rows[0]._tr
            trpr = tr.get_or_add_trPr()
            if trpr.find(qn("w:tblHeader")) is None:
                trpr.append(trpr.makeelement(qn("w:tblHeader"), {}))
            for cell in table.rows[0].cells:
                for para in cell.paragraphs:
                    para.paragraph_format.space_after = Pt(2)
                    for run in para.runs:
                        run.font.bold = True
                        run.font.size = Pt(9.5)
            for row in table.rows[1:]:
                for cell in row.cells:
                    for para in cell.paragraphs:
                        para.paragraph_format.space_after = Pt(2)
                        for run in para.runs:
                            run.font.size = Pt(9.5)

    # 首个一级标题改成 Title（封面标题），否则它和 "0. …" 一个级别，层次看着乱
    for para in doc.paragraphs:
        if para.text.strip():
            if para.style.name == 'Heading 1':
                try:
                    para.style = doc.styles['Title']
                except KeyError:
                    break
                for run in para.runs:
                    run.font.size = Pt(20)
                    run.font.color.rgb = RGBColor(0x14, 0x20, 0x1B)
                    set_east_asian(run)
                para.paragraph_format.space_after = Pt(14)
            break

    for para in doc.paragraphs:
        if para.style.name == 'Normal' and para.text.strip():
            para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        for run in para.runs:
            if run.font.name is None:
                run.font.name = CJK
                set_east_asian(run)

    doc.save(str(path))
    return {
        "段落": len(doc.paragraphs),
        "表格": tables,
        "内嵌图": len(doc.inline_shapes),
        "缩过的图": scaled,
        "字节": path.stat().st_size,
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    ref = build_reference().resolve()
    print("参考样式：", ref)
    for src, dst in FILES:
        src_path = BASE / src
        if not src_path.is_file():
            print("跳过（不存在）", src)
            continue
        target = (OUT / dst).resolve()
        subprocess.run(
            [PANDOC, src_path.name, "-f", "gfm", "-t", "docx",
             "-o", str(target), "--resource-path=.", "--reference-doc", str(ref)],
            cwd=str(BASE.resolve()), check=True,
        )
        info = postprocess(target)
        print(f"{dst:26} {info}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
