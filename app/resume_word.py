from io import BytesIO

from docx import Document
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


def table_for(doc, rows):
    headings = [
        ("date", "기간 / 일자", 36),
        ("title", "내용", 102),
        ("state", "상태 / 등급", 32),
    ]
    columns = [
        (key, label, width)
        for key, label, width in headings
        if any(r[key] for r in rows)
    ]
    if not columns:
        return
    table = doc.add_table(rows=1, cols=len(columns))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    used = sum(x[2] for x in columns)
    widths = [
        Mm(
            width
            + (
                170 - used
                if i == max(range(len(columns)), key=lambda j: columns[j][2])
                else 0
            )
        )
        for i, (_, _, width) in enumerate(columns)
    ]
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


def create_docx(view):
    doc = Document()
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    doc.core_properties.title = "이력서"
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin = page.right_margin = Mm(20)
    page.top_margin = page.bottom_margin = Mm(18)
    for name, size in (("Normal", 10.5), ("Title", 20), ("Heading 1", 12)):
        style = doc.styles[name]
        style.font.name = "Malgun Gothic"
        fonts = style.element.get_or_add_rPr().rFonts
        for theme in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme"):
            fonts.attrib.pop(qn("w:" + theme), None)
        fonts.set(qn("w:eastAsia"), "맑은 고딕")
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string("202020")
        style.font.bold = name != "Normal"
        style.paragraph_format.space_after = Pt(3)
        style.paragraph_format.line_spacing = 1.30
        props = style.element.get_or_add_pPr()
        border = props.find(qn("w:pBdr"))
        if border is not None:
            props.remove(border)
    doc.styles["Heading 1"].paragraph_format.space_before = Pt(12)
    doc.add_paragraph("이력서", "Title")
    basic = view["basic"]
    if basic.get("name"):
        name = doc.add_paragraph().add_run(basic["name"])
        name.bold, name.font.size = True, Pt(15)
    for line in (
        basic.get("role"),
        join(basic.get("phone"), basic.get("email")),
        basic.get("intro"),
    ):
        if line:
            doc.add_paragraph(line)
    for section in view["sections"]:
        doc.add_heading(section["label"], level=1)
        rows = section["rows"]
        if all(not r["notes"] and not r["url"] for r in rows):
            table_for(doc, rows)
            continue
        for row in rows:
            if row["title"] or row["date"] or row["state"]:
                p = doc.add_paragraph()
                p.paragraph_format.space_before = Pt(4)
                p.paragraph_format.keep_with_next = bool(row["notes"] or row["url"])
                p.add_run(row["title"]).bold = True
                meta = join(row["date"], row["state"])
                if meta:
                    p.add_run(("   " if row["title"] else "") + meta)
            for note in row["notes"]:
                p = doc.add_paragraph()
                p.add_run(note["label"] + "  ").bold = True
                p.add_run(note["text"])
            if row["url"]:
                link(doc.add_paragraph(), row["url"], row["url"])
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
