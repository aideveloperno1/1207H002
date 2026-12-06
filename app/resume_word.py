from io import BytesIO

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_TAB_ALIGNMENT
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Mm, Pt, RGBColor

from .resume_layout import join


def link(paragraph, url, text):
    relation = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    node = OxmlElement("w:hyperlink")
    node.set(qn("r:id"), relation)
    run = paragraph.add_run(text)
    run.font.underline = True
    run.font.color.rgb = RGBColor.from_string("225342")
    node.append(run._r)
    paragraph._p.append(node)


def table_for(doc, rows, columns):
    if not columns:
        return
    table = doc.add_table(rows=1, cols=len(columns))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    desired = {"date": 38, "title": 55, "org": 32, "state": 22, "expires": 23}
    widths_mm = [desired[key] for key, _ in columns]
    widest = widths_mm.index(max(widths_mm))
    widths_mm[widest] += 170 - sum(widths_mm)
    widths = [Mm(value) for value in widths_mm]
    for col, width in zip(table.columns, widths):
        col.width = width
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for index, values in enumerate(
        [[c[1] for c in columns]] + [[r[c[0]] for c in columns] for r in rows]
    ):
        row = table.rows[0] if index == 0 else table.add_row()
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, width, value in zip(row.cells, widths, values):
            cell.width = width
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            para = cell.paragraphs[0]
            para.paragraph_format.space_before = Pt(2)
            para.paragraph_format.space_after = Pt(2)
            para.paragraph_format.keep_with_next = index == 0
            run = para.add_run(value)
            run.bold = index == 0
            if index == 0:
                shade = OxmlElement("w:shd")
                shade.set(qn("w:fill"), "ECEFEB")
                cell._tc.get_or_add_tcPr().append(shade)


def entry(doc, row, section_key):
    parts = []
    if row["title"] or row["date"]:
        heading = doc.add_paragraph(row["title"], "Experience Title")
        if row["date"]:
            date = heading.add_run(("\t" if row["title"] else "") + row["date"])
            date.bold = False
            date.font.size = Pt(9)
            date.font.color.rgb = RGBColor.from_string("4F5B65")
        parts.append(heading)
    if row["meta"]:
        parts.append(doc.add_paragraph(row["meta"], "Experience Detail"))
    for note in row["notes"]:
        paragraph = doc.add_paragraph()
        if note["label"]:
            paragraph.add_run(note["label"] + "  ").bold = True
        paragraph.add_run(note["text"])
        parts.append(paragraph)
    if row["url"]:
        paragraph = doc.add_paragraph()
        link(paragraph, row["url"], "프로젝트 보기" if section_key == "projects" else "링크 열기")
        parts.append(paragraph)
    # Keep compact entries together. Long descriptions can flow across pages;
    # the title and technology line always lead into the first description.
    compact = sum(len(p.text) for p in parts) <= 360 and sum(p.text.count("\n") + 1 for p in parts) <= 7
    for i, paragraph in enumerate(parts):
        paragraph.paragraph_format.keep_with_next = i < len(parts) - 1 and (
            compact or paragraph.style.name in ("Experience Title", "Experience Detail")
        )


def create_docx(view):
    doc = Document()
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    doc.core_properties.title = "이력서"
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin = page.right_margin = Mm(20)
    page.top_margin = page.bottom_margin = Mm(18)
    for name, size, bold, color, before, after in (
        ("Normal", 10.5, False, "242B30", 0, 3),
        ("Title", 24, True, "151A1C", 0, 1),
        ("Career Target", 14, True, "265C50", 0, 2),
        ("Heading 1", 14, True, "265C50", 11, 3),
        ("Experience Title", 11.5, True, "171E21", 6, 1),
        ("Experience Detail", 9.5, False, "4F5B65", 0, 3),
    ):
        style = doc.styles[name] if name in doc.styles else doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.font.name = "Malgun Gothic"
        fonts = style.element.get_or_add_rPr().rFonts
        for theme in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme"):
            fonts.attrib.pop(qn("w:" + theme), None)
        fonts.set(qn("w:eastAsia"), "맑은 고딕")
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.font.bold = bold
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.line_spacing = 1.15
        style.paragraph_format.widow_control = True
        props = style.element.get_or_add_pPr()
        border = props.find(qn("w:pBdr"))
        if border is not None:
            props.remove(border)
    doc.styles["Experience Title"].paragraph_format.tab_stops.add_tab_stop(Mm(169), WD_TAB_ALIGNMENT.RIGHT)
    doc.styles["Heading 1"].paragraph_format.keep_with_next = True
    basic = view["basic"]
    doc.add_paragraph(basic.get("name") or "이력서", "Title")
    for line, style in (
        (basic.get("role"), "Career Target"),
        (join(basic.get("phone"), basic.get("email")), "Experience Detail"),
        (basic.get("intro"), "Normal"),
    ):
        if line:
            doc.add_paragraph(line, style)
    for section in view["sections"]:
        doc.add_heading(section["label"], level=1)
        rows = section["rows"]
        if section["columns"]:
            table_for(doc, rows, section["columns"])
            continue
        for row in rows:
            entry(doc, row, section["key"])
    if view["trailingIntro"]:
        doc.add_heading("자기소개", level=1)
        doc.add_paragraph(view["trailingIntro"])
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
