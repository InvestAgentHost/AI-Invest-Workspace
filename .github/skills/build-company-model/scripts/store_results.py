#!/usr/bin/env python3
"""Store the calculated results in a workbook written by build_workbook.py.

    python3 store_results.py MODEL.xlsx [--soffice PATH]

openpyxl writes formulas without results. Excel calculates them on opening, but a preview (Finder,
iCloud, a phone, mail) and readers such as pandas show every formula cell and every chart empty. This script lets
LibreOffice calculate a COPY, reads the results, and writes them beside the formulas in the original
file's own XML, and into the charts. Formulas, formats, links and comments are not touched, and Excel still recalculates
on opening. Exit 0 done, 3 no engine (the file is left as it was), 1 a result is missing.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape, unescape
import zipfile

from openpyxl import load_workbook
from openpyxl.reader import excel as reader

CELL = re.compile(r'<c r="([A-Z]+[0-9]+)"([^>]*)><f>(.*?)</f><v\s*/>\s*</c>|<c r="([A-Z]+[0-9]+)"([^>]*)><f>(.*?)</f><v></v></c>', re.S)


def load_cells(path):
    """The results of a workbook without its charts: a chart another program wrote can be more than openpyxl can read."""
    find, reader.find_images = reader.find_images, lambda *_a: ([], [])
    try:
        return load_workbook(path, data_only=True)
    finally:
        reader.find_images = find


def recalculated(book, soffice, folder):
    copy = Path(folder) / "in" / book.name
    copy.parent.mkdir()
    shutil.copyfile(book, copy)
    out = Path(folder) / "out"
    subprocess.run([soffice, f"-env:UserInstallation=file://{folder}/profile", "--headless", "--convert-to", "xlsx",
                    "--outdir", str(out), str(copy)], check=True, capture_output=True, timeout=300)
    return load_cells(out / book.name)


def cell_xml(ref, attrs, formula, value):
    attrs = re.sub(r'\s+t="[^"]*"', "", attrs)
    if isinstance(value, bool):
        kind, text = ' t="b"', str(int(value))
    elif isinstance(value, (int, float)):
        kind, text = "", repr(value)
    elif isinstance(value, str) and value.startswith("#"):
        kind, text = ' t="e"', escape(value)
    else:                                    # LibreOffice gives None for a formula that returns ""
        kind, text = ' t="str"', escape(value or "")
    return f'<c r="{ref}"{attrs}{kind}><f>{formula}</f><v>{text}</v></c>'


CHART_REF = re.compile(r"<((?:c:)?)(cat|val)><(?:c:)?(?:num|str)Ref><(?:c:)?f>([^<]+)</(?:c:)?f></(?:c:)?(?:num|str)Ref></(?:c:)?(?:cat|val)>")


def chart_xml(text, done):
    """The values a chart draws, stored in the chart itself: a preview has no other source."""
    def put(m):
        c, part, ref = m.group(1, 2, 3)
        name, _, span = unescape(ref).rpartition("!")
        cells = [x for row in done[name.strip("'").replace("''", "'")][span.replace("$", "")] for x in row]
        kind, points = ("str" if part == "cat" else "num"), ""
        for i, x in enumerate(cells):
            if x.value is None or part == "val" and (isinstance(x.value, bool) or not isinstance(x.value, (int, float))):
                continue
            points += f'<{c}pt idx="{i}"><{c}v>{escape(str(x.value))}</{c}v></{c}pt>'
        fmt = "" if part == "cat" else f"<{c}formatCode>General</{c}formatCode>"
        return (f'<{c}{part}><{c}{kind}Ref><{c}f>{ref}</{c}f><{c}{kind}Cache>{fmt}<{c}ptCount val="{len(cells)}"/>{points}'
                f"</{c}{kind}Cache></{c}{kind}Ref></{c}{part}>")
    return CHART_REF.sub(put, text)


def store(book, soffice):
    book = Path(book).resolve()
    with tempfile.TemporaryDirectory() as folder:
        done = recalculated(book, soffice, folder)
        names = load_workbook(book, read_only=True).sheetnames
        tmp, stored = Path(folder) / "result.xlsx", 0
        with zipfile.ZipFile(book) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in src.infolist():
                data = src.read(item.filename)
                m = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", item.filename)
                if m:                        # openpyxl numbers the sheet files in workbook order
                    ws = done[names[int(m[1]) - 1]]

                    def put(c):
                        nonlocal stored
                        ref, attrs, formula = (c[1], c[2], c[3]) if c[1] else (c[4], c[5], c[6])
                        stored += 1
                        return cell_xml(ref, attrs, formula, ws[ref].value)
                    data = CELL.sub(put, data.decode("utf-8")).encode("utf-8")
                elif item.filename.startswith("xl/charts/chart"):
                    data = chart_xml(data.decode("utf-8"), done).encode("utf-8")
                dst.writestr(item, data)
        formulas = sum(1 for ws in load_workbook(tmp) for row in ws.iter_rows() for c in row if c.data_type == "f")
        if formulas != stored:
            print(f"store_results: {formulas} formulas, {stored} results; file left as it was")
            return 1
        shutil.copyfile(tmp, book)
    print(f"store_results: {stored} results stored in {book.name}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--soffice", default=os.environ.get("WORKBOOK_CHECK_SOFFICE") or shutil.which("soffice"))
    a = ap.parse_args(argv)
    if not a.soffice:
        print("store_results: no LibreOffice; previews will show formula cells empty until Excel saves the file")
        return 3
    return store(a.workbook, a.soffice)


if __name__ == "__main__":
    sys.exit(main())
