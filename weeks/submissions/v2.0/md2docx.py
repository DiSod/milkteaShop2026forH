"""把 v2.0 的 Markdown 提交件转成 DOCX（pandoc + python-docx 后处理）。

做法：与 v1.0 同一套管线（见 ../v1.0 的生成过程）
1) 用 pandoc 自带的 reference.docx 做底，改掉正文字体/字号/行距与标题字号（含 eastAsia 中文字体）；
2) pandoc 逐个转换，--resource-path 指向 v2.0 目录，让内嵌图（若有）真正嵌进去；
3) python-docx 后处理：页边距、图片限宽到版心、表格加网格线并让表头行跨页重复。

依赖：pandoc 2.10+、python-docx。
用法：在仓库根目录执行 `python weeks/submissions/v2.0/md2docx.py`
"""

import pathlib
import subprocess
import sys
import tempfile

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BASE = pathlib.Path("weeks/submissions/v2.0")
OUT = BASE / "docx"
PANDOC = r"D:\PROGARMMING\python-anaconda\Scripts\pandoc.exe"
WORK = pathlib.Path(tempfile.mkdtemp(prefix="md2docx-"))  # 中间件不进仓库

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

    for name in ("Caption", "Image Caption"):
        if name in [s.name for s in styles]:
            st = get_style(doc, name)
            st.font.size = Pt(9)
            st.font.color.rgb = RGBColor(0x43, 0x56, 0x4D)
            set_east_asian(st)

    ref2 = WORK / "ref-cn.docx"
    doc.save(str(ref2))
    return ref2


def _column_weights(table, ncols):
    """按每列「最长内容」估权重：中文按 2 个字宽、英文按 1 个。取最长而非平均，
    因为一格长文本会换行，而一列里最长的那个决定了它需要多少宽度。"""
    weights = []
    for ci in range(ncols):
        longest = 0
        for row in table.rows:
            cells = row.cells
            if ci < len(cells):
                for line in cells[ci].text.splitlines() or [""]:
                    longest = max(longest, sum(2 if ord(ch) > 127 else 1 for ch in line))
        weights.append(max(longest, 4))
    return weights


def _water_fill(weights, total, min_w):
    """按权重分配总宽，同时保证每列不低于 min_w；不足的部分从宽列里按比例扣。"""
    n = len(weights)
    if min_w * n >= total:
        min_w = max(total // (n * 2), 400)
    fixed = {}
    while True:
        free = [i for i in range(n) if i not in fixed]
        rest = total - sum(fixed.values())
        wsum = sum(weights[i] for i in free)
        cur = {i: int(rest * weights[i] / wsum) for i in free}
        thin = [i for i in free if cur[i] < min_w]
        if not thin:
            fixed.update(cur)
            break
        for i in thin:
            fixed[i] = min_w
        if len(fixed) >= n:
            break
    widths = [fixed[i] for i in range(n)]
    widths[-1] += total - sum(widths)
    return widths


def fix_table_grid(table, total_twips):
    """pandoc 2.10 的表格没有 w:tblGrid，列宽缺失会让表格塌掉。这里按内容权重重建。"""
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

    widths = _water_fill(_column_weights(table, ncols), total_twips, 780)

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

    for para in doc.paragraphs:
        if para.style.name == "Normal" and para.text.strip():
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
