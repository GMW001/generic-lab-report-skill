# -*- coding: utf-8 -*-
"""Rebuild the non-data-structures E2E fixture (requires python-docx, test-only)."""
from pathlib import Path

from docx import Document


SECTIONS = [
    ("一、实验目的", "掌握酸碱中和滴定的基本操作，理解指示剂变色的判定依据。"),
    ("二、实验原理", "说明中和反应的计量关系及指示剂选择依据。"),
    ("三、数据记录与处理", "记录滴定体积、计算浓度并说明误差来源。"),
    ("四、实验小结（包括收获、心得体会、注意事项、存在问题及解决办法、建议等）", None),
]


def build(path):
    doc = Document()
    doc.add_paragraph("大学化学实验报告")
    table = doc.add_table(rows=len(SECTIONS), cols=1)
    table.style = "Table Grid"
    for row, (heading, prompt) in zip(table.rows, SECTIONS):
        cell = row.cells[0]
        cell.text = heading
        if prompt:
            cell.add_paragraph(prompt)
    doc.save(str(path))


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "generic_chemistry_template.docx"
    build(out)
    print(out)
