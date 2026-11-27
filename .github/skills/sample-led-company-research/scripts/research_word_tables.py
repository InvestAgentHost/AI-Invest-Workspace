"""Apply the shared research style to a populated, editable python-docx table."""

from __future__ import annotations

import json
from pathlib import Path

from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor


_STYLE = Path(__file__).resolve().parent.parent / "assets/research-chart-style.json"


def _child(parent, name, *, before=(), **attributes):
    tag = qn(f"w:{name}")
    child = parent.find(tag)
    if child is None:
        child = OxmlElement(f"w:{name}")
        successors = {qn(f"w:{item}") for item in before}
        following = next((item for item in parent if item.tag in successors), None)
        if following is None:
            parent.append(child)
        else:
            following.addprevious(child)
    for attribute, value in attributes.items():
        child.set(qn(f"w:{attribute}"), str(value))
    return child


def style_word_table(
    table,
    *,
    numeric_columns=(),
    group_rows=(),
    emphasis_rows=(),
    highlight_cells=(),
    style_path=None,
):
    """Style a standard table with a single repeating header and expanding rows.

    Set appropriate column widths before calling. Give zero-based indices for
    numeric columns and grouped or emphasized rows, or (row, column) pairs
    for individual highlights. Captions and notes remain ordinary paragraphs.
    """
    theme = json.loads(Path(style_path or _STYLE).read_text(encoding="utf-8"))
    style = theme["word_table"]
    numeric_columns = set(numeric_columns)
    group_rows = set(group_rows)
    emphasis_rows = set(emphasis_rows)
    highlight_cells = set(highlight_cells)

    table.style = "Normal Table"
    table.autofit = False
    props = table._tbl.tblPr
    borders = _child(
        props, "tblBorders",
        before=("shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription"),
    )
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        _child(
            borders, edge, val="single", sz=style["border_size_eighth_pt"],
            color=style["grid"].removeprefix("#"),
        )
    margins = _child(
        props, "tblCellMar", before=("tblLook", "tblCaption", "tblDescription"),
    )
    for edge in ("top", "left", "bottom", "right"):
        direction = "vertical" if edge in ("top", "bottom") else "horizontal"
        _child(margins, edge, w=style[f"{direction}_padding_twips"], type="dxa")

    color = RGBColor.from_string(style["text"].removeprefix("#"))
    for row_index, row in enumerate(table.rows):
        header = row_index == 0
        row_properties = row._tr.get_or_add_trPr()
        _child(row_properties, "cantSplit", before=("trHeight", "tblHeader"), val="1")
        if header:
            _child(row_properties, "tblHeader", val="1")
        for column, cell in enumerate(row.cells):
            emphasized = row_index in emphasis_rows or (row_index, column) in highlight_cells
            fill = "#FFFFFF"
            if header:
                fill = style["header_fill"]
            elif emphasized:
                fill = style["emphasis_fill"]
            elif row_index in group_rows:
                fill = style["group_fill"]
            shading = _child(
                cell._tc.get_or_add_tcPr(), "shd",
                before=("noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"),
                val="clear", color="auto", fill=fill.removeprefix("#"),
            )
            for attribute in ("themeFill", "themeFillTint", "themeFillShade"):
                shading.attrib.pop(qn(f"w:{attribute}"), None)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER

            for paragraph in cell.paragraphs:
                paragraph.alignment = (
                    WD_ALIGN_PARAGRAPH.RIGHT if column in numeric_columns else WD_ALIGN_PARAGRAPH.LEFT
                )
                layout = paragraph.paragraph_format
                layout.space_before = layout.space_after = Pt(0)
                layout.line_spacing = 1.13
                layout.keep_with_next = header or row_index in group_rows
                for run in paragraph.runs:
                    run.font.name = style["latin_font"]
                    run.font.size = Pt(style["font_size_pt"])
                    run.font.color.rgb = color
                    if header or emphasized or row_index in group_rows:
                        run.bold = True
                    fonts = run._element.get_or_add_rPr().get_or_add_rFonts()
                    fonts.set(qn("w:eastAsia"), style["chinese_font"])
                    for name in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme"):
                        fonts.attrib.pop(qn(f"w:{name}"), None)
