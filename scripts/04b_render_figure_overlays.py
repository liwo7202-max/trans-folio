#!/usr/bin/env python3
"""Step 4b: Cross-platform zero-occlusion in-image Chinese label renderer.

Uses pixel-accurate OCR boxes (macOS Vision or Windows/Linux RapidOCR via ocr_engine.py)
to place crisp Chinese labels directly beside each English text element with 0% English
occlusion:
1. Prefer clean in-place blank slot immediately adjacent to the English box.
2. Automatically expand the closest outer margin with a thin leader line when crowded.
3. Images marked skip=true (e.g., code_or_config, no_text) are copied untouched.
"""

from __future__ import annotations

import argparse
import re
import shutil
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from common import find_cjk_font, job_dir, load_json, save_json
from ocr_engine import run_batch_ocr

HOMOGLYPH_TRANS = str.maketrans("АВЕКМНОРСТХаеорсух", "ABEKMHOPCTXaeopcyx")


def load_cjk_font(size: int) -> ImageFont.FreeTypeFont:
    font_path = find_cjk_font()
    if font_path is None:
        raise FileNotFoundError(
            "未找到可用的系统中文字体。macOS 请确认系统字体完整；"
            "Windows 需微软雅黑/黑体；Linux 请安装 fonts-noto-cjk。"
        )
    return ImageFont.truetype(str(font_path), size=size, index=0)


def norm_str(s: str) -> str:
    s = s.translate(HOMOGLYPH_TRANS)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def expand_annotation_items(items: list[dict[str, str]]) -> list[tuple[str, str, str]]:
    """Expand slash-grouped items like 'Choose / Cancel' without splitting paths like '.../flow/triana'."""
    pairs: list[tuple[str, str, str]] = []
    for it in items:
        loc = str(it.get("location", ""))
        en_raw = str(it.get("en", "")).strip()
        zh_raw = str(it.get("zh", "")).strip()
        if not en_raw or not zh_raw:
            continue
        if " / " in en_raw and "/" in zh_raw:
            en_parts = [p.strip() for p in re.split(r"\s+/\s+", en_raw) if p.strip()]
            zh_parts = [p.strip() for p in re.split(r"\s*/\s*", zh_raw) if p.strip()]
            if len(en_parts) == len(zh_parts) and len(en_parts) > 1:
                for ep, zp in zip(en_parts, zh_parts):
                    pairs.append((loc, ep, zp))
                continue
        pairs.append((loc, en_raw, zh_raw))
    return pairs


def shorten_label(zh: str, max_chars: int = 14) -> str:
    s = zh.strip()
    if len(s) <= max_chars:
        return s
    m = re.match(r"^([^（(]{2,14})[（(]([^）)]+)[）)]$", s)
    if m:
        head, tail = m.group(1).strip(), m.group(2).strip()
        if len(head) + len(tail) + 2 <= max_chars + 2:
            return f"{head}（{tail}）"
        if re.search(r"[\u4e00-\u9fff]", tail) and len(tail) <= 7 and len(head) + len(tail) + 1 <= max_chars + 2:
            return f"{head}：{tail}"
        return head
    return s


def match_ocr_box(
    en: str,
    ocr_boxes: list[dict[str, Any]],
    used_indices: set[int],
) -> tuple[int | None, dict[str, Any] | None]:
    target = norm_str(en)
    if not target:
        return None, None
    target_core = norm_str(re.sub(r"\([^)]*\)", "", en)) or target

    best_idx: int | None = None
    best_score = 0.0
    for idx, b in enumerate(ocr_boxes):
        if idx in used_indices:
            continue
        cand = norm_str(b["text"])
        if not cand:
            continue
        if target == cand or target_core == cand:
            score = 1.0
        elif target_core in cand and len(target_core) >= 4:
            ratio = len(target_core) / max(len(cand), 1)
            score = 0.72 + 0.26 * ratio
        elif cand in target_core and len(cand) >= 4:
            ratio = len(cand) / max(len(target_core), 1)
            score = 0.70 + 0.24 * ratio
        else:
            r1 = SequenceMatcher(None, target, cand).ratio()
            r2 = SequenceMatcher(None, target_core, cand).ratio()
            score = max(r1, r2)
            tw = target_core.split()
            cw = cand.split()
            if tw and cw and len(tw[0]) >= 4 and SequenceMatcher(None, tw[0], cw[0]).ratio() >= 0.78:
                score = max(score, 0.72 * SequenceMatcher(None, tw[0], cw[0]).ratio() + 0.22 * r2)
        if score > best_score:
            best_score = score
            best_idx = idx

    if best_idx is not None and best_score >= 0.64:
        return best_idx, ocr_boxes[best_idx]
    return None, None


def detect_menu_desc_col_x(ocr_boxes: list[dict[str, Any]], img_w: int) -> int | None:
    candidates = [b["x1"] for b in ocr_boxes if img_w * 0.28 <= b["x1"] <= img_w * 0.48 and len(b["text"].strip()) >= 5]
    if len(candidates) < 4:
        return None
    best_x, best_cnt = None, 0
    for x in candidates:
        cnt = sum(1 for ox in candidates if abs(ox - x) <= 18)
        if cnt > best_cnt:
            best_cnt, best_x = cnt, x
    return best_x if best_cnt >= 4 else None


def find_row_span(
    box: dict[str, Any],
    ocr_boxes: list[dict[str, Any]],
    image_type: str,
    menu_desc_x: int | None,
) -> tuple[tuple[int, int, int, int], bool]:
    x1, y1, x2, y2 = box["x1"], box["y1"], box["x2"], box["y2"]
    if image_type != "gui_screenshot" or menu_desc_x is None:
        return (x1, y1, x2, y2), False
    cy = (y1 + y2) / 2.0
    if x2 < menu_desc_x - 10:
        for other in ocr_boxes:
            if other is box:
                continue
            ocy = (other["y1"] + other["y2"]) / 2.0
            if abs(ocy - cy) <= 22 and abs(other["x1"] - menu_desc_x) <= 20:
                return (
                    min(x1, other["x1"]),
                    min(y1, other["y1"]),
                    max(x2, other["x2"]),
                    max(y2, other["y2"]),
                ), True
    return (x1, y1, x2, y2), False


def rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad: int = 0) -> bool:
    return not (a[2] + pad <= b[0] or a[0] - pad >= b[2] or a[3] + pad <= b[1] or a[1] - pad >= b[3])


def measure_pill(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, pad_x: int = 9, pad_y: int = 4) -> tuple[int, int]:
    bb = draw.textbbox((0, 0), text, font=font)
    return (bb[2] - bb[0]) + 2 * pad_x, (bb[3] - bb[1]) + 2 * pad_y


def draw_pill(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    style: str = "inplace",
) -> None:
    x1, y1, x2, y2 = rect
    if style == "inplace":
        fill = (239, 246, 255, 238)
        outline = (37, 99, 235, 220)
        fg = (23, 37, 84, 255)
    else:
        fill = (255, 251, 235, 245)
        outline = (37, 99, 235, 230)
        fg = (15, 23, 42, 255)
    draw.rounded_rectangle([x1, y1, x2, y2], radius=6, fill=fill, outline=outline, width=2)
    bb = draw.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    tx = x1 + ((x2 - x1) - tw) // 2 - bb[0]
    ty = y1 + ((y2 - y1) - th) // 2 - bb[1]
    draw.text((tx, ty), text, font=font, fill=fg)


def render_annotated_figure(
    raw_png: Path,
    out_png: Path,
    ann: dict[str, Any],
    ocr_boxes: list[dict[str, Any]],
) -> dict[str, Any]:
    if ann.get("skip") or not ann.get("items") or not ocr_boxes:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(raw_png, out_png)
        return {"mode": "untouched", "placed": 0, "inplace": 0, "callout": 0, "unmatched": 0}

    im = Image.open(raw_png).convert("RGBA")
    img_w, img_h = im.size
    image_type = ann.get("image_type", "gui_screenshot")

    heights = sorted(max(12, b["y2"] - b["y1"]) for b in ocr_boxes)
    med_h = heights[len(heights) // 2] if heights else 24
    font_size = (
        max(22, min(28, int(round(med_h * 1.15))))
        if image_type == "diagram_or_chart"
        else max(23, min(29, int(round(med_h * 1.05))))
    )
    font = load_cjk_font(font_size)
    tmp_draw = ImageDraw.Draw(im)

    ocr_obstacles = [(b["x1"] - 8, b["y1"] - 4, b["x2"] + 8, b["y2"] + 4) for b in ocr_boxes]
    menu_desc_x = detect_menu_desc_col_x(ocr_boxes, img_w) if image_type == "gui_screenshot" else None

    pairs = expand_annotation_items(ann.get("items", []))
    used_ocr: set[int] = set()
    matched: list[dict[str, Any]] = []
    unmatched = 0

    for _loc, en, zh in pairs:
        idx, box = match_ocr_box(en, ocr_boxes, used_ocr)
        if idx is None or box is None:
            unmatched += 1
            continue
        used_ocr.add(idx)
        anchor, is_menu_row = find_row_span(box, ocr_boxes, image_type, menu_desc_x)
        max_len = 12 if is_menu_row else (14 if image_type == "diagram_or_chart" else 16)
        short_zh = shorten_label(zh, max_chars=max_len)
        pw, ph = measure_pill(tmp_draw, short_zh, font)
        matched.append({"en": en, "zh": short_zh, "anchor": anchor, "is_menu_row": is_menu_row, "pw": pw, "ph": ph})

    matched.sort(key=lambda m: (m["anchor"][1], m["anchor"][0]))

    placed_inplace: list[dict[str, Any]] = []
    placed_rects: list[tuple[int, int, int, int]] = []
    callouts_right: list[dict[str, Any]] = []
    callouts_left: list[dict[str, Any]] = []
    callouts_bottom: list[dict[str, Any]] = []

    inner_pad = 12
    max_inner_x = img_w - 28 if image_type == "gui_screenshot" else img_w - 8

    for item in matched:
        ax1, ay1, ax2, ay2 = item["anchor"]
        pw, ph = item["pw"], item["ph"]
        cx, cy = (ax1 + ax2) // 2, (ay1 + ay2) // 2

        cand_right = (ax2 + 12, cy - ph // 2, ax2 + 12 + pw, cy - ph // 2 + ph)
        cand_below = (cx - pw // 2, ay2 + 5, cx - pw // 2 + pw, ay2 + 5 + ph)
        cand_above = (cx - pw // 2, ay1 - ph - 5, cx - pw // 2 + pw, ay1 - 5)
        cand_left = (ax1 - pw - 12, cy - ph // 2, ax1 - 12, cy - ph // 2 + ph)

        if item["is_menu_row"]:
            candidates = [cand_right]
        elif image_type == "diagram_or_chart":
            candidates = [cand_below, cand_right, cand_above, cand_left]
        else:
            candidates = [cand_right, cand_below, cand_left, cand_above]

        chosen_rect: tuple[int, int, int, int] | None = None
        for r in candidates:
            x1, y1, x2, y2 = r
            if x1 < inner_pad or y1 < inner_pad or x2 > max_inner_x or y2 > img_h - inner_pad:
                continue
            if any(rects_overlap(r, ob, pad=2) for ob in ocr_obstacles):
                continue
            if any(rects_overlap(r, pr, pad=5) for pr in placed_rects):
                continue
            chosen_rect = r
            break

        if chosen_rect is not None:
            item["rect"] = chosen_rect
            placed_inplace.append(item)
            placed_rects.append(chosen_rect)
        else:
            if img_h < 220:
                callouts_bottom.append(item)
            elif item["is_menu_row"] or (ax2 - ax1) > img_w * 0.45 or (img_w - ax2) <= ax1:
                callouts_right.append(item)
            else:
                callouts_left.append(item)

    pad_l = (max(c["pw"] for c in callouts_left) + 52) if callouts_left else 0
    pad_r = (max(c["pw"] for c in callouts_right) + 52) if callouts_right else 0
    pad_b = (max(c["ph"] for c in callouts_bottom) + 42) if callouts_bottom else 0

    new_w, new_h = img_w + pad_l + pad_r, img_h + pad_b
    canvas = Image.new("RGBA", (new_w, new_h), (255, 255, 255, 255))
    canvas.alpha_composite(im, (pad_l, 0))
    overlay = Image.new("RGBA", (new_w, new_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for item in placed_inplace:
        rx1, ry1, rx2, ry2 = item["rect"]
        rect = (rx1 + pad_l, ry1, rx2 + pad_l, ry2)
        ax1, ay1, ax2, ay2 = item["anchor"]
        if rx1 >= ax2:
            tick_y = (ry1 + ry2) // 2
            draw.line([(ax2 + pad_l + 3, tick_y), (rect[0] - 2, tick_y)], fill=(37, 99, 235, 160), width=2)
        draw_pill(draw, rect, item["zh"], font, style="inplace")

    def render_side_callouts(items_list: list[dict[str, Any]], side: str) -> None:
        if not items_list:
            return
        items_list.sort(key=lambda c: (c["anchor"][1] + c["anchor"][3]) / 2.0)
        ys: list[int] = []
        cur_y = 8
        for c in items_list:
            ideal_y = int((c["anchor"][1] + c["anchor"][3]) / 2.0 - c["ph"] / 2.0)
            y = max(cur_y, ideal_y)
            ys.append(y)
            cur_y = y + c["ph"] + 10
        overflow = (ys[-1] + items_list[-1]["ph"] + 8) - new_h
        if overflow > 0:
            ys = [max(4, y - overflow) for y in ys]

        for c, y in zip(items_list, ys):
            ax1, ay1, ax2, ay2 = c["anchor"]
            acy = (ay1 + ay2) // 2
            if side == "right":
                px1 = pad_l + img_w + 26
                rect = (px1, y, px1 + c["pw"], y + c["ph"])
                src_pt = (ax2 + pad_l + 4, acy)
                elbow_x = pad_l + img_w + 12
                dst_pt = (px1, y + c["ph"] // 2)
            else:
                px2 = pad_l - 26
                rect = (px2 - c["pw"], y, px2, y + c["ph"])
                src_pt = (ax1 + pad_l - 4, acy)
                elbow_x = pad_l - 12
                dst_pt = (px2, y + c["ph"] // 2)
            line_col = (37, 99, 235, 205)
            draw.line([src_pt, (elbow_x, src_pt[1]), (elbow_x, dst_pt[1]), dst_pt], fill=line_col, width=2)
            draw.ellipse([src_pt[0] - 4, src_pt[1] - 4, src_pt[0] + 4, src_pt[1] + 4], fill=line_col)
            draw_pill(draw, rect, c["zh"], font, style="callout")

    render_side_callouts(callouts_right, "right")
    render_side_callouts(callouts_left, "left")

    if callouts_bottom:
        cur_x = 16
        y = img_h + 22
        for c in callouts_bottom:
            ax1, ay1, ax2, ay2 = c["anchor"]
            acx = (ax1 + ax2) // 2 + pad_l
            x1 = max(cur_x, min(new_w - c["pw"] - 12, acx - c["pw"] // 2))
            rect = (x1, y, x1 + c["pw"], y + c["ph"])
            src_pt = (acx, ay2 + 3)
            dst_pt = ((rect[0] + rect[2]) // 2, rect[1])
            line_col = (37, 99, 235, 205)
            draw.line([src_pt, dst_pt], fill=line_col, width=2)
            draw.ellipse([src_pt[0] - 4, src_pt[1] - 4, src_pt[0] + 4, src_pt[1] + 4], fill=line_col)
            draw_pill(draw, rect, c["zh"], font, style="callout")
            cur_x = rect[2] + 12

    final_img = Image.alpha_composite(canvas, overlay).convert("RGB")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(out_png, dpi=(300, 300))

    return {
        "mode": "annotated",
        "placed": len(placed_inplace) + len(callouts_right) + len(callouts_left) + len(callouts_bottom),
        "inplace": len(placed_inplace),
        "callout": len(callouts_right) + len(callouts_left) + len(callouts_bottom),
        "unmatched": unmatched,
        "output_size_px": [new_w, new_h],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="将图内中文标注零遮挡贴在对应英文旁边（跨平台 OCR）")
    parser.add_argument("--book", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument("--ocr", choices=["auto", "vision", "rapidocr"], default="auto", help="OCR 后端（默认 auto）")
    args = parser.parse_args()

    work = job_dir(args.book, args.job)
    manifest = load_json(work / "figures_manifest.json")
    ann_path = work / "figure_annotations.json"
    annotations = load_json(ann_path) if ann_path.is_file() else {}

    ocr_json = work / "figures_ocr.json"
    ocr_map = load_json(ocr_json) if ocr_json.is_file() else run_batch_ocr(work / "figures", ocr_json, backend=args.ocr)

    out_dir = work / "figures_annotated"
    report: dict[str, Any] = {}
    for fig in manifest:
        fig_id = fig["fig_id"]
        raw_png = work / fig["png_path"]
        out_png = out_dir / f"{fig_id}.png"
        ann = annotations.get(fig_id, {"skip": True, "items": []})
        boxes = ocr_map.get(raw_png.name, [])
        stats = render_annotated_figure(raw_png, out_png, ann, boxes)
        report[fig_id] = stats
        print(
            f"[OK] {fig_id}: mode={stats['mode']} placed={stats['placed']} "
            f"(inplace={stats['inplace']}, callout={stats['callout']}, unmatched={stats['unmatched']})"
        )

    save_json(work / "figures_overlay_report.json", report)
    print(f"[DONE] 图内标注渲染完成 -> {out_dir}")


if __name__ == "__main__":
    main()
