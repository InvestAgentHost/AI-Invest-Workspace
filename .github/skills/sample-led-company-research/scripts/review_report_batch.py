#!/usr/bin/env python3
"""盘点一份或多份标准七章 Word 研报，输出供人工复核的 Markdown。"""
from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
from zlib import error as ZlibError

from inspect_docx_reference import inspect_docx


CHAPTERS = (
    "商业模式", "竞争格局", "行业需求", "经营表现", "基本面与资本配置", "管理层与治理", "盈利预测与现价估值",
)
CHAPTER_NUMBERS = {name: i for i, name in enumerate(CHAPTERS, 1)}
NUMERAL = r"[0-9]+|[一二三四五六七八九十]+|[IVXLCDM]+"
PREFIX = re.compile(
    rf"^(?:第(?P<ordinal>{NUMERAL})章|\((?P<bracket>{NUMERAL})\)|(?P<plain>{NUMERAL}))"
    r"(?:[、.．:：)）\-—])?$", re.I,
)
APPENDIX = re.compile(r"^(?:附录|附表|参考文献|参考资料|资料与口径|资料来源|appendix|references)", re.I)
TOC_TITLES = {"目录", "目次", "contents", "tableofcontents"}
PREFACE_TITLES = {"首页", "封面", "摘要", "投资结论", "投资摘要", "执行摘要", "报告摘要", "executivesummary"}
TOC_STYLE = re.compile(r"^(?:toc|目录)\s*[0-9]+$", re.I)
VISUAL_KIND = {"picture": "嵌图", "chart": "原生图表", "table": "可编辑表"}


def compact(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).split())


def chapter_heading(text: str) -> tuple[int, str] | None:
    text = compact(text)
    for name, number in CHAPTER_NUMBERS.items():
        if not text.endswith(name):
            continue
        prefix = text[:len(text) - len(name)]
        if not prefix:
            return number, ""
        match = PREFIX.fullmatch(prefix)
        if match:
            return number, next(group for group in match.groups() if group)
    return None


def correct_number(numeral: str, number: int) -> bool:
    if not numeral:
        return True
    if numeral.isascii() and numeral.isdecimal():
        return numeral.lstrip("0") == str(number)
    return numeral.upper() in ("一二三四五六七"[number - 1], ("I", "II", "III", "IV", "V", "VI", "VII")[number - 1])


def reserved(heading: str) -> str:
    name = compact(heading).casefold()
    if name in TOC_TITLES:
        return "目录"
    if name in PREFACE_TITLES:
        return "前置"
    if APPENDIX.match(name):
        return "附录及资料"
    return ""


@dataclass
class Evidence:
    counts: Counter = field(default_factory=Counter)
    first: str = "—"

    def add(self, items: list[dict]) -> None:
        for item in items:
            kind = item["kind"]
            if kind not in VISUAL_KIND:
                continue
            self.counts[kind] += 1
            if self.first == "—":
                paragraph = item.get("paragraph")
                if paragraph:
                    self.first = f"段 {paragraph}（{VISUAL_KIND[kind]}）"
                else:
                    head = next((cell for cell in item["first_row"] if cell.strip()), "")
                    label = "可编辑表" + (f"，表头「{head[:26]}」" if head else "")
                    self.first = f"正文块 {item['body_block']}（{label}）"


@dataclass
class Occurrence:
    number: int
    paragraph: int
    numeral: str
    evidence: Evidence = field(default_factory=Evidence)


def summarize(report: dict) -> tuple[list[Occurrence], dict[str, Evidence]]:
    sections = report["chapter_evidence"]["sections"]
    headings = {h["paragraph"]: h for h in report["headings"]}
    levels: dict[int, set[int]] = defaultdict(set)
    for section in sections:
        h = headings.get(section["heading_paragraph"])
        if not h or TOC_STYLE.fullmatch(h["style"]) or any(reserved(a) for a in section["heading_path"][:-1]):
            continue
        match = chapter_heading(h["text"])
        if match:
            levels[h["level"]].add(match[0])
    # Support both top-level chapters and chapters below a document-wide title.
    level = min(levels, key=lambda n: (-len(levels[n]), n)) if levels else 1
    chapters = []
    regions = {name: Evidence() for name in ("前置", "目录", "附录及资料", "其他正文")}
    # Child headings inherit their parent’s section; after a nested appendix or
    # a TOC section closes, the next sibling inherits from the parent again.
    stack = []
    current = regions["前置"]
    in_appendix = False
    for section in sections:
        h = headings.get(section["heading_paragraph"])
        if h:
            depth = h["level"]
            while stack and stack[-1][0] >= depth:
                stack.pop()
            current = stack[-1][1] if stack else regions["前置" if not chapters else "其他正文"]
            reserved_section = stack[-1][2] if stack else ""
            role = reserved(h["text"])
            if role == "附录及资料" and depth <= level:
                in_appendix = True
            if in_appendix:
                reserved_section = "附录及资料"
            elif reserved_section != "附录及资料":
                local_role = "目录" if TOC_STYLE.fullmatch(h["style"]) else role
                reserved_section = local_role or reserved_section
            match = chapter_heading(h["text"])
            if reserved_section:
                current = regions[reserved_section]
            elif match and depth == level:
                chapter = Occurrence(match[0], h["paragraph"], match[1])
                chapters.append(chapter)
                current = chapter.evidence
            elif depth <= level:
                current = regions["其他正文" if chapters else "前置"]
            stack.append((depth, current, reserved_section))
        current.add(section["items"])
    return chapters, regions


def markdown_cell(value: str) -> str:
    return " ".join(value.splitlines()).replace("|", r"\|")


def print_report(path: Path, report: dict) -> None:
    chapters, regions = summarize(report)
    print(f"## {markdown_cell(str(path))}\n")
    print("| 章节 | 标题段号 | 嵌图 | 原生图表 | 可编辑表 | 首个图表位置 | 待核读 |")
    print("|---|---:|---:|---:|---:|---|---|")
    counts = Counter(c.number for c in chapters)
    by_chapter = defaultdict(list)
    previous = 0
    for chapter in chapters:
        notes = []
        if counts[chapter.number] > 1:
            notes.append("重复标题")
        if chapter.number < previous:
            notes.append("顺序异常")
        if not correct_number(chapter.numeral, chapter.number):
            notes.append("题名前编号与章序不符")
        if not chapter.evidence.counts:
            notes.append("未识别到图表")
        by_chapter[chapter.number].append((chapter, notes))
        previous = max(previous, chapter.number)
    total = Counter()
    for number, name in enumerate(CHAPTERS, 1):
        if not by_chapter[number]:
            print(f"| {number} {name} | — | — | — | — | — | 未识别到正文标题 |")
        for chapter, notes in by_chapter[number]:
            counts_for_section = chapter.evidence.counts
            total.update(counts_for_section)
            cells = [f"{number} {name}", str(chapter.paragraph),
                     *(str(counts_for_section[kind]) for kind in VISUAL_KIND),
                     chapter.evidence.first, "、".join(notes) or "—"]
            print("| " + " | ".join(markdown_cell(cell) for cell in cells) + " |")
    print(f"| **七章合计** | | {total['picture']} | {total['chart']} | {total['table']} | | |")
    sequence = " → ".join(str(ch.number) for ch in chapters) or "无"
    print(f"\n实际识别顺序为 {sequence}。")
    for name, evidence in regions.items():
        if evidence.counts:
            amounts = "、".join(f"{evidence.counts[k]} 个{label}" for k, label in VISUAL_KIND.items() if evidence.counts[k])
            print(f"{name}另有{amounts}。")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="+", metavar="REPORT.docx")
    args = parser.parse_args()
    print("# 七章 Word 图表盘点\n")
    print("段号是文档主体顶层段落的顺序。正文块号按 Word 底层文档顺序定位表格。仅识别标准章名及常见编号，"
          "按实际标题层级归章。每个外层原生表计一次，表内图随表核读。"
          "图表计数用于定位；证据内容与最终版面需打开 Word 核对。\n")
    failures = 0
    for path in args.reports:
        try:
            report = inspect_docx(path, chapter_evidence=True)
        except (OSError, ValueError, KeyError, BadZipFile, ParseError, RuntimeError, ZlibError) as exc:
            print(f"无法读取 {path}：{exc}", file=sys.stderr)
            failures += 1
            continue
        print_report(path, report)
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
