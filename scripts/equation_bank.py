"""Lossless original PDF equation bank builder (single-column & double-column aware).

Extracts pure-math display equations directly from the original digital PDF:
- For XeLaTeX mode: packs true vector PDF clips into a single font-deduplicated `equations.pdf`.
- For Lightweight mode: optionally renders crisp 300 DPI PNGs into `equations_png/`.
- Supports double-column academic papers (IEEE / Elsevier / arXiv): clips strictly within the
  equation's column (left, right, or full-width spanning) so adjacent-column prose never bleeds in.
- Supports bilingual mode (`allow_reuse=True`): when the same display equation appears in both
  the English block and Chinese block, reuses the exact same page in `equations.pdf` (0 extra size).
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import pymupdf

from common import load_json

MATH_SAFE_WORDS = {
    "if", "for", "and", "or", "with", "where", "else", "otherwise", "when", "then",
    "min", "max", "sin", "cos", "tan", "cot", "sec", "csc", "sinh", "cosh", "tanh",
    "asin", "acos", "atan", "log", "ln", "exp", "lim", "sup", "inf", "arg", "det",
    "div", "grad", "curl", "rot", "sgn", "sign", "erf", "erfc", "mod", "const",
    "all", "any", "not", "in", "on", "at", "of", "to", "by", "as", "is", "are",
    "the", "no", "yes", "true", "false", "zero", "one", "bed", "surf", "surface",
    "bottom", "top", "ref", "crit", "eff", "eq", "mol", "turb", "back", "net",
    "dry", "wet", "old", "new", "beg", "end", "avg", "rms", "std", "abs", "tot",
    "total", "obs", "calc", "est", "wave", "curr", "wind", "mud", "sand", "silt",
    "veg", "ice", "hor", "ver", "rad", "up", "down", "left", "right", "out",
    "flow", "tide", "sed", "susp", "load", "flux", "drag", "fric", "visc", "diff",
    "adv", "disp", "open", "closed", "free", "fixed", "local", "global", "mean",
    "peak", "dir", "deg", "sec", "day", "hour", "year", "time", "depth", "width",
    "length", "height", "slope", "angle", "phase", "freq", "loss", "train", "test",
    "var", "cov", "prob", "exp", "diag", "rank", "trace", "norm", "softmax", "relu",
}


def discover_mineru_sources(work_dir: Path) -> list[tuple[dict[str, Any], Path]]:
    """Locate (job_meta, *_content_list.json) in work_dir or sibling part* dirs for merged books."""
    sources: list[tuple[dict[str, Any], Path]] = []

    def try_dir(d: Path) -> None:
        job_p = d / "job.json"
        m_dir = d / "parsed" / "mineru_raw"
        if job_p.is_file() and m_dir.is_dir():
            cands = sorted(m_dir.rglob("*_content_list.json"))
            if cands:
                sources.append((load_json(job_p), cands[0]))

    try_dir(work_dir)
    if not sources and work_dir.parent.is_dir():
        for sib in sorted(work_dir.parent.iterdir()):
            if sib.is_dir() and sib != work_dir and sib.name.startswith("part"):
                try_dir(sib)
    return sources


def has_long_english_prose(text: str) -> bool:
    if re.search(r"\([A-Z][a-z]+[^)]*(?:19|20)\d{2}[a-z]?\)", text):
        return True
    if re.search(r"^\s*(?:the|for|where|with|in|this|that|here|from|and)\s+[A-Za-z\-]+\s+[a-z]{3,}", text, re.I):
        return True
    words = re.findall(r"[A-Za-z]{3,}", text)
    non_math = [w.lower() for w in words if w.lower() not in MATH_SAFE_WORDS]
    if len(non_math) >= 4:
        return True
    if re.search(r"(?:\b[a-z]{3,}\s+){3}[a-z]{3,}\b", text):
        run_words = [w for w in re.findall(r"\b[a-z]{3,}\b", text) if w not in MATH_SAFE_WORDS]
        if len(run_words) >= 3:
            return True
    return False


def detect_page_columns(page: pymupdf.Page) -> list[tuple[float, float]]:
    """Detect whether page is single-column [(x0, x1)] or double-column [(lx0, lx1), (rx0, rx1)]."""
    w, h = page.rect.width, page.rect.height
    left_blocks: list[tuple[float, float]] = []
    right_blocks: list[tuple[float, float]] = []
    wide_blocks: list[tuple[float, float]] = []

    for b in page.get_text("blocks"):
        x0, y0, x1, y1 = b[0], b[1], b[2], b[3]
        if y0 < 55 or y1 > h - 50 or b[6] != 0:
            continue
        bw = x1 - x0
        if bw >= w * 0.52:
            wide_blocks.append((x0, x1))
        elif 0.20 * w <= bw <= 0.48 * w:
            if x1 <= 0.53 * w:
                left_blocks.append((x0, x1))
            elif x0 >= 0.47 * w:
                right_blocks.append((x0, x1))

    # Double-column page if both left and right columns have >= 2 distinct prose blocks
    if len(left_blocks) >= 2 and len(right_blocks) >= 2:
        lx0 = sorted(b[0] for b in left_blocks)[len(left_blocks) // 4]
        lx1 = sorted(b[1] for b in left_blocks)[3 * len(left_blocks) // 4]
        rx0 = sorted(b[0] for b in right_blocks)[len(right_blocks) // 4]
        rx1 = sorted(b[1] for b in right_blocks)[3 * len(right_blocks) // 4]
        if rx0 > lx1 + 4.0:
            return [(lx0, lx1), (rx0, rx1)]

    if wide_blocks:
        wx0 = sorted(b[0] for b in wide_blocks)[len(wide_blocks) // 4]
        wx1 = sorted(b[1] for b in wide_blocks)[3 * len(wide_blocks) // 4]
        if (wx1 - wx0) >= w * 0.52:
            return [(wx0, wx1)]

    return [(max(36.0, w * 0.10), min(w - 36.0, w * 0.90))]


def refine_equation_rect(
    page: pymupdf.Page,
    bbox_norm: list[float],
    columns: list[tuple[float, float]],
) -> tuple[pymupdf.Rect | None, str, bool]:
    """Compute a tight, non-clipping, prose-free clip rectangle.
    Returns (rect, status, is_narrow_column)."""
    w, h = page.rect.width, page.rect.height
    ex0 = bbox_norm[0] / 1000.0 * w
    ey0 = bbox_norm[1] / 1000.0 * h
    ex1 = bbox_norm[2] / 1000.0 * w
    ey1 = bbox_norm[3] / 1000.0 * h

    if (ey1 - ey0) < 6 or (ex1 - ex0) < 10:
        return None, "degenerate_bbox", False

    # Determine horizontal span (respects double-column boundaries!)
    is_narrow = False
    if len(columns) == 2:
        (lx0, lx1), (rx0, rx1) = columns
        gutter_mid = (lx1 + rx0) / 2.0
        if ex1 <= gutter_mid + 8.0:
            col_x0, col_x1 = lx0, lx1
            is_narrow = True
        elif ex0 >= gutter_mid - 8.0:
            col_x0, col_x1 = rx0, rx1
            is_narrow = True
        else:
            col_x0, col_x1 = lx0, rx1
    else:
        col_x0, col_x1 = columns[0]

    # Line-level vertical neighbor detection strictly within the same horizontal column
    above_y2 = 0.0
    below_y1 = h
    for blk in page.get_text("dict").get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            lx0, ly0, lx1, ly1 = ln["bbox"]
            # Ignore lines in the opposite column on two-column pages
            if lx1 < col_x0 - 4 or lx0 > col_x1 + 4:
                continue
            if ly1 <= ey0 + 1.5 and ly1 > above_y2:
                above_y2 = ly1
            if ly0 >= ey1 - 1.5 and ly0 < below_y1:
                below_y1 = ly0

    pad_y = 3.0
    clip_y0 = max(0.0, ey0 - pad_y)
    clip_y1 = min(h, ey1 + pad_y)
    if above_y2 > 0 and (ey0 - above_y2) < 16.0:
        clip_y0 = max(clip_y0, (above_y2 + ey0) / 2.0 + 0.6)
    if below_y1 < h and (below_y1 - ey1) < 16.0:
        clip_y1 = min(clip_y1, (ey1 + below_y1) / 2.0 - 0.6)

    clip_x0 = max(12.0, min(col_x0 - 2.0, ex0 - 4.0))
    clip_x1 = min(w - 12.0, max(col_x1 + 2.0, ex1 + 4.0))
    # Never cross into the opposite column on narrow two-column equations
    if is_narrow and len(columns) == 2:
        (lx0, lx1), (rx0, rx1) = columns
        gutter_mid = (lx1 + rx0) / 2.0
        if col_x1 == lx1:
            clip_x1 = min(clip_x1, gutter_mid - 1.5)
        else:
            clip_x0 = max(clip_x0, gutter_mid + 1.5)

    rect = pymupdf.Rect(clip_x0, clip_y0, clip_x1, clip_y1)
    if rect.width < 20 or rect.height < 8:
        return None, "tiny_rect", is_narrow

    clip_txt = page.get_text("text", clip=rect).strip()
    if not clip_txt:
        return None, "empty_clip", is_narrow
    if has_long_english_prose(clip_txt):
        return None, "contains_english_prose", is_narrow
    return rect, "ok", is_narrow


class EquationBankBuilder:
    """Matches pure-math display equations to original PDF bboxes and builds `equations.pdf` / PNGs."""

    def __init__(
        self,
        work_dir: Path,
        source_pdf_path: Path,
        export_pngs: bool = False,
        allow_reuse: bool = False,
    ) -> None:
        self.work_dir = work_dir
        self.source_pdf_path = source_pdf_path
        self.export_pngs = export_pngs
        self.allow_reuse = allow_reuse
        self.by_page: dict[int, list[dict[str, Any]]] = {}
        self.by_id: dict[str, dict[str, Any]] = {}
        self.cached_clips: dict[tuple[int, int], dict[str, Any]] = {}
        self.used_keys: set[tuple[int, int]] = set()
        self.bank_doc: pymupdf.Document | None = None
        self.src_doc: pymupdf.Document | None = None
        self.col_cache: dict[int, list[tuple[float, float]]] = {}
        self.page_count = 0
        self.matched_count = 0
        self.fallback_latex_count = 0
        self.png_dir = work_dir / "equations_png"
        self._load_sources()

    def _load_sources(self) -> None:
        if not self.source_pdf_path.is_file():
            return
        sources = discover_mineru_sources(self.work_dir)
        eq_seq = 0
        for job_meta, cl_path in sources:
            l2o = {p["local_page"]: p["orig_page"] for p in job_meta.get("page_map", [])}
            raw_items = load_json(cl_path)
            for it in raw_items:
                if it.get("type") != "equation":
                    continue
                bbox = it.get("bbox")
                if not (isinstance(bbox, list) and len(bbox) == 4):
                    continue
                local_p = int(it.get("page_idx", 0)) + 1
                orig_p = l2o.get(local_p)
                if not orig_p:
                    continue
                eq_seq += 1
                eq_txt = (it.get("text") or "").strip()
                tm = re.search(r"\\tag\{([^}]+)\}", eq_txt)
                tag = tm.group(1).strip() if tm else ""
                rec = {
                    "eq_id": f"eq_{eq_seq:04d}",
                    "orig_page": orig_p,
                    "bbox_norm": bbox,
                    "text": eq_txt,
                    "tag": tag,
                }
                lst = self.by_page.setdefault(orig_p, [])
                rec["page_idx_in_list"] = len(lst)
                lst.append(rec)
                self.by_id[rec["eq_id"]] = rec

        if self.by_page:
            self.src_doc = pymupdf.open(self.source_pdf_path)
            self.bank_doc = pymupdf.open()
            if self.export_pngs:
                self.png_dir.mkdir(parents=True, exist_ok=True)

    @property
    def enabled(self) -> bool:
        return self.src_doc is not None and self.bank_doc is not None

    @staticmethod
    def _norm_eq(s: str) -> str:
        return re.sub(r"[\s$\\]+", "", s)

    def _find_match(self, orig_page: int | None, draft_body: str, eq_id_hint: str | None = None) -> dict[str, Any] | None:
        if eq_id_hint and eq_id_hint in self.by_id:
            rec = self.by_id[eq_id_hint]
            key = (rec["orig_page"], rec["page_idx_in_list"])
            if self.allow_reuse or key not in self.used_keys:
                return rec

        if orig_page is None:
            return None

        tm = re.search(r"\\tag\{([^}]+)\}", draft_body)
        draft_tag = tm.group(1).strip() if tm else ""

        if draft_tag:
            for p in (orig_page, orig_page - 1, orig_page + 1):
                for rec in self.by_page.get(p, []):
                    key = (p, rec["page_idx_in_list"])
                    if not self.allow_reuse and key in self.used_keys:
                        continue
                    if rec["tag"] == draft_tag:
                        return rec

        draft_norm = self._norm_eq(draft_body)
        best_rec = None
        best_score = 0.0
        for p in (orig_page, orig_page - 1, orig_page + 1):
            for rec in self.by_page.get(p, []):
                key = (p, rec["page_idx_in_list"])
                if not self.allow_reuse and key in self.used_keys:
                    continue
                cand_norm = self._norm_eq(rec["text"])
                if not cand_norm:
                    continue
                score = SequenceMatcher(None, draft_norm[:240], cand_norm[:240]).ratio()
                if p == orig_page:
                    score += 0.08
                if score > best_score:
                    best_score = score
                    best_rec = rec
            if best_rec is not None and best_score >= 0.55 and p == orig_page:
                return best_rec

        if best_rec is not None and best_score >= 0.45:
            return best_rec
        return None

    def try_embed_equation(
        self,
        orig_page: int | None,
        draft_body: str,
        eq_id_hint: str | None = None,
    ) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        if re.search(r"[\u4e00-\u9fff]", draft_body):
            self.fallback_latex_count += 1
            return None

        rec = self._find_match(orig_page, draft_body, eq_id_hint=eq_id_hint)
        if rec is None:
            self.fallback_latex_count += 1
            return None

        pno = rec["orig_page"]
        key = (pno, rec["page_idx_in_list"])
        if key in self.cached_clips:
            return self.cached_clips[key]

        assert self.src_doc is not None and self.bank_doc is not None
        if not (1 <= pno <= len(self.src_doc)):
            self.fallback_latex_count += 1
            return None

        src_page = self.src_doc[pno - 1]
        if pno not in self.col_cache:
            self.col_cache[pno] = detect_page_columns(src_page)
        columns = self.col_cache[pno]

        rect, _status, is_narrow = refine_equation_rect(src_page, rec["bbox_norm"], columns)
        if rect is None:
            self.fallback_latex_count += 1
            return None

        self.used_keys.add(key)
        new_p = self.bank_doc.new_page(width=rect.width, height=rect.height)
        new_p.show_pdf_page(new_p.rect, self.src_doc, pno - 1, clip=rect)
        self.page_count += 1
        self.matched_count += 1

        png_rel = ""
        if self.export_pngs:
            png_name = f"eq_{self.page_count:04d}.png"
            src_page.get_pixmap(dpi=300, clip=rect).save(self.png_dir / png_name)
            png_rel = f"equations_png/{png_name}"

        info = {
            "page": self.page_count,
            "width_pt": round(rect.width, 2),
            "height_pt": round(rect.height, 2),
            "is_narrow": is_narrow,
            "png_rel": png_rel,
            "orig_page": pno,
            "tag": rec["tag"],
        }
        self.cached_clips[key] = info
        return info

    def save_and_close(self) -> Path | None:
        out_path: Path | None = None
        if self.bank_doc is not None and self.page_count > 0:
            out_path = self.work_dir / "equations.pdf"
            self.bank_doc.save(out_path, garbage=4, deflate=True)
        if self.bank_doc is not None:
            self.bank_doc.close()
        if self.src_doc is not None:
            self.src_doc.close()
        return out_path
