# -*- coding: utf-8 -*-
"""两遍法生成目录页码：解析 PDF 每页文本，定位各标题所在页，换算成正文页码。"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDF = os.path.join(ROOT, "docs", "report", "分布式数据库大作业报告（2026版）.pdf")
PAGES = os.path.join(ROOT, "docs", "report", "toc_pages.json")
sys.path.insert(0, os.path.join(ROOT, "tools"))
from build_report import TOC_ITEMS  # noqa: E402


def norm(s):
    return re.sub(r"\s+", "", s)


def page_texts():
    out = subprocess.run(["pdftotext", "-layout", PDF, "-"], capture_output=True, text=True)
    return out.stdout.split("\f")


def main():
    pages = page_texts()
    normed = [norm(p) for p in pages]
    body_start = None
    for i, t in enumerate(normed):
        if "课程给出了四个可选方向" in t and "第1章绪论" in t:
            body_start = i          # 0-based
            break
    if body_start is None:
        raise SystemExit("未找到正文起始页")
    offset = body_start          # 绝对页(1-based)=body_start+1 → 正文页 1
    result = {}
    for level, title in TOC_ITEMS:
        key = norm(title)
        for i in range(body_start, len(normed)):
            if key in normed[i]:
                result[title] = i + 1 - offset
                break
    missing = [t for _, t in TOC_ITEMS if t not in result]
    with open(PAGES, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print("正文起始绝对页:", body_start + 1, "条目:", len(result), "缺:", missing)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
