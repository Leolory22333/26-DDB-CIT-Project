# -*- coding: utf-8 -*-
"""排版基础工具：字体、段落、表格、图表题注、页眉页码。"""
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Cm, RGBColor

SONG = "宋体"
HEI = "黑体"
GRAY = "595959"


def set_run(run, size=12, bold=False, font=SONG, color=None):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = font
    run._element.rPr.rFonts.set(qn("w:eastAsia"), font)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    return run


def para(doc, text="", size=12, bold=False, font=SONG, align="left", indent=True,
         before=0, after=0, line=20, color=None, keep=False):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = Pt(line)
    pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    if indent:
        p.paragraph_format.first_line_indent = Pt(size * 2)
    p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
                   "just": WD_ALIGN_PARAGRAPH.JUSTIFY, "right": WD_ALIGN_PARAGRAPH.RIGHT}[align]
    if keep:
        p.paragraph_format.keep_with_next = True
    if text:
        set_run(p.add_run(text), size=size, bold=bold, font=font, color=color)
    return p


def heading(doc, text, level=1):
    size = {1: 16, 2: 14, 3: 12}[level]
    before = {1: 18, 2: 12, 3: 6}[level]
    after = {1: 12, 2: 6, 3: 3}[level]
    p = para(doc, text, size=size, bold=(level != 3), font=HEI, indent=False,
             before=before, after=after, line=20, keep=True)
    if level == 1:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    # 让 Word 目录能识别层级
    pPr = p._p.get_or_add_pPr()
    outline = OxmlElement("w:outlineLvl")
    outline.set(qn("w:val"), str(level - 1))
    pPr.append(outline)
    return p


def caption(doc, text, before=6, after=3):
    return para(doc, text, size=10.5, bold=False, font=SONG, align="center",
                indent=False, before=before, after=after, line=16, keep=True)


def shade(cell, color="F2F2F2"):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tcPr.append(shd)


def set_cell(cell, text, size=9.5, bold=False, align="center", font=SONG):
    cell.vertical_alignment = 1        # 垂直居中
    cell.paragraphs[0].text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.line_spacing = Pt(14)
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER}[align]
    for i, line in enumerate(str(text).split("\n")):
        if i:
            run = p.add_run()
            run.add_break()
        set_run(p.add_run(line), size=size, bold=bold, font=font)


def table(doc, headers, rows, widths, caption_text=None, size=9.5,
          header_fill="F2F2F2", align="center"):
    if caption_text:
        caption(doc, caption_text)
    ncol = len(widths)
    t = doc.add_table(rows=1, cols=ncol)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    # 固定列宽：写入 tblLayout 与 tblGrid，否则 Word/LO 会按等宽重排
    tblPr = t._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)
    grid = t._tbl.find(qn("w:tblGrid"))
    for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
        gc.set(qn("w:w"), str(int(Cm(w).twips)))
    t.style = "Table Grid"
    for i, w in enumerate(widths):
        for row in t.rows:
            row.cells[i].width = Cm(w)
    for i, h in enumerate(headers):
        set_cell(t.rows[0].cells[i], h, size=size, bold=True)
        shade(t.rows[0].cells[i], header_fill)
    # 表头跨页重复
    trPr = t.rows[0]._tr.get_or_add_trPr()
    th = OxmlElement("w:tblHeader")
    trPr.append(th)
    for r in rows:
        cells = t.add_row().cells
        for i, v in enumerate(r):
            for j in range(len(cells)):
                cells[j].width = Cm(widths[j])
            set_cell(cells[i], v, size=size,
                     align=("left" if (i == 0 and align != "center") else align))
    for row in t.rows:
        for i, w in enumerate(widths):
            row.cells[i].width = Cm(w)
        trPr = row._tr.get_or_add_trPr()
        cs = OxmlElement("w:cantSplit")      # 行内不跨页断开
        trPr.append(cs)
    if len(rows) <= 6:                       # 小表整体不跨页
        for row in list(t.rows)[:-1]:
            for cell in row.cells:
                for cp in cell.paragraphs:
                    cp.paragraph_format.keep_with_next = True
    return t


def figure(doc, path, width_cm, caption_text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(path, width=Cm(width_cm))
    cap = caption(doc, caption_text, before=0, after=6)
    cap.paragraph_format.keep_with_next = False


def page_break(doc):
    from docx.enum.text import WD_BREAK
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def field(paragraph, instr):
    """在段落里插入一个域（如 PAGE）。fldSimple 必须是段落子元素，不能塞进 run。"""
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), instr)
    r = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "18")
    rPr.append(sz)
    r.append(rPr)
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    fld.append(r)
    paragraph._p.append(fld)
    return fld


def header_text(section, text, page_field=True):
    h = section.header
    h.is_linked_to_previous = False
    p = h.paragraphs[0]
    p.text = ""
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if text:
        set_run(p.add_run(text + "    "), size=9)
    if page_field:
        field(p, "PAGE")


def footer_page_number(section):
    f = section.footer
    f.is_linked_to_previous = False
    for extra in f.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    p = f.paragraphs[0]
    p.text = ""
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field(p, "PAGE")


def pg_num_type(section, fmt="decimal", start=None):
    sectPr = section._sectPr
    for el in sectPr.findall(qn("w:pgNumType")):
        sectPr.remove(el)
    el = OxmlElement("w:pgNumType")
    el.set(qn("w:fmt"), fmt)
    if start is not None:
        el.set(qn("w:start"), str(start))
    sectPr.append(el)
