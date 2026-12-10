#!/usr/bin/env python3
"""Step 3: Render high-DPI figures directly from slice.pdf using bbox + margin,
and audit for edge-clipping / anomalies (optionally applying visual-audit bbox fixes).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageChops

from common import job_dir, load_json, save_json


def check_white_border(image_path: Path, threshold: int = 248) -> dict:
    """Detect whether non-white pixels touch any border (edge-clipping risk)."""
    img = Image.open(image_path).convert("RGB")
    # Treat near-white (>= threshold) as pure white to tolerate slight anti-aliasing
    gray = img.convert("L")
    mask = gray.point(lambda p: 255 if p < threshold else 0)
    bbox = mask.getbbox()
    if bbox is None:
        return {"status": "BLANK", "margins_px": [0, 0, 0, 0]}
    margins = [bbox[0], bbox[1], img.width - bbox[2], img.height - bbox[3]]
    status = "PASS" if min(margins) >= 3 else "EDGE_TOUCH"
    return {"status": status, "margins_px": margins, "size_px": [img.width, img.height]}


def main() -> None:
    parser = argparse.ArgumentParser(description="从原 PDF 按 300 DPI 精准裁切图片并检测贴边异常")
    parser.add_argument("--book", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument("--dpi", type=int, default=300, help="裁图分辨率（默认 300 DPI）")
    parser.add_argument("--margin-pt", type=float, default=5.0, help="外扩白边余量（默认 5.0 pt）")
    parser.add_argument(
        "--apply-fixes",
        action="store_true",
        help="读取 figures_bbox_fixes.json 中人工/视觉复核修正后的 bbox 重新裁切",
    )
    args = parser.parse_args()

    work = job_dir(args.book, args.job)
    meta = load_json(work / "job.json")
    content_list = load_json(work / "parsed" / "content_list.json")
    slice_pdf = work / meta["slice_pdf"]

    fixes: dict[str, list[float]] = {}
    fixes_path = work / "figures_bbox_fixes.json"
    if args.apply_fixes and fixes_path.is_file():
        fixes = load_json(fixes_path)

    fig_dir = work / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    manifest: list[dict] = []
    audit_count = 0

    with fitz.open(slice_pdf) as doc:
        for item in content_list:
            if item.get("type") != "image":
                continue
            fig_id = item["fig_id"]
            local_page = int(item["local_page"])
            orig_page = int(item["orig_page"])
            bbox = fixes.get(fig_id) or item.get("bbox_pt")
            if not bbox or len(bbox) != 4:
                manifest.append(
                    {
                        "fig_id": fig_id,
                        "orig_page": orig_page,
                        "status": "MISSING_BBOX",
                        "needs_visual_audit": True,
                    }
                )
                audit_count += 1
                continue

            page = doc[local_page - 1]
            m = args.margin_pt
            clip = fitz.Rect(
                max(0.0, bbox[0] - m),
                max(0.0, bbox[1] - m),
                min(page.rect.width, bbox[2] + m),
                min(page.rect.height, bbox[3] + m),
            )
            pix = page.get_pixmap(dpi=args.dpi, clip=clip)
            out_png = fig_dir / f"{fig_id}.png"
            pix.save(out_png)

            border_check = check_white_border(out_png)
            # Flag anomalies: edge touching, blank, or suspiciously tiny/thin strips
            w_pt, h_pt = clip.width, clip.height
            aspect = max(w_pt / max(h_pt, 1.0), h_pt / max(w_pt, 1.0))
            needs_audit = (
                border_check["status"] != "PASS"
                or w_pt < 30
                or h_pt < 30
                or aspect > 12.0
            )
            if needs_audit:
                audit_count += 1

            manifest.append(
                {
                    "fig_id": fig_id,
                    "local_page": local_page,
                    "orig_page": orig_page,
                    "bbox_pt": [round(clip.x0, 2), round(clip.y0, 2), round(clip.x1, 2), round(clip.y1, 2)],
                    "png_path": f"figures/{fig_id}.png",
                    "audit_page_png": f"audit_pages/orig_p{orig_page:04d}.png",
                    "caption_en": item.get("caption_en", ""),
                    "border_check": border_check,
                    "needs_visual_audit": needs_audit,
                }
            )

    save_json(work / "figures_manifest.json", manifest)
    print(f"[OK] 共裁切 {len(manifest)} 张图（{args.dpi} DPI）-> {fig_dir}")
    if audit_count:
        print(f"[WARN] 其中 {audit_count} 张触发贴边/尺寸预警，请查看 figures_manifest.json 中的 needs_visual_audit 项")
    else:
        print("[OK] 全部图片白边与尺寸检测通过，无贴边异常")


if __name__ == "__main__":
    main()
