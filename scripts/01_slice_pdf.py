#!/usr/bin/env python3
"""Step 1: Slice target physical pages from a source PDF and render audit page PNGs."""

from __future__ import annotations

import argparse
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

from common import job_dir, parse_page_spec, save_json


def main() -> None:
    parser = argparse.ArgumentParser(description="切分源 PDF 指定物理页并渲染审校页图")
    parser.add_argument("--pdf", required=True, help="源 PDF 绝对路径")
    parser.add_argument("--book", required=True, help="书目标识，如 delft3d-flow")
    parser.add_argument("--job", required=True, help="任务/章节标识，如 ch03-grid")
    parser.add_argument("--pages", required=True, help="1起算物理页范围，如 45-60 或 1-15")
    parser.add_argument("--audit-dpi", type=int, default=150, help="整页审校图 DPI（默认 150）")
    args = parser.parse_args()

    src_pdf = Path(args.pdf).expanduser().resolve()
    if not src_pdf.is_file():
        raise FileNotFoundError(f"找不到源 PDF: {src_pdf}")

    work = job_dir(args.book, args.job)
    pages_dir = work / "audit_pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    with fitz.open(src_pdf) as doc:
        selected = parse_page_spec(args.pages, len(doc))
        sliced = fitz.open()
        page_map: list[dict] = []

        for local_idx, orig_page_no in enumerate(selected, start=1):
            sliced.insert_pdf(doc, from_page=orig_page_no - 1, to_page=orig_page_no - 1)
            page = doc[orig_page_no - 1]
            pix = page.get_pixmap(dpi=args.audit_dpi)
            png_name = f"orig_p{orig_page_no:04d}.png"
            pix.save(pages_dir / png_name)
            page_map.append(
                {
                    "local_page": local_idx,
                    "orig_page": orig_page_no,
                    "width_pt": round(page.rect.width, 2),
                    "height_pt": round(page.rect.height, 2),
                    "audit_png": f"audit_pages/{png_name}",
                }
            )

        out_pdf = work / "slice.pdf"
        sliced.save(out_pdf)
        sliced.close()

    meta = {
        "book": args.book,
        "job": args.job,
        "source_pdf": str(src_pdf),
        "pages_spec": args.pages,
        "selected_pages": selected,
        "slice_pdf": "slice.pdf",
        "page_map": page_map,
    }
    save_json(work / "job.json", meta)
    print(f"[OK] 已切出 {len(selected)} 页 -> {out_pdf}")
    print(f"[OK] 审校页图已保存至 -> {pages_dir}")


if __name__ == "__main__":
    main()
