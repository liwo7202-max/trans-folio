#!/usr/bin/env python3
"""Step 2: Parse slice.pdf via MinerU (CLI / Open API) or PyMuPDF fallback.

Outputs inside workspaces/<book>/<job>/parsed/:
- raw.md                 Markdown with [[FIG:fig_001]] placeholders
- content_list.json      Normalized block list (text/image/table/equation with page & bbox)
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pymupdf as fitz
import requests

from common import job_dir, load_json, save_json

MINERU_API_BASE = "https://mineru.net/api/v4"


def parse_with_mineru_cloud(slice_pdf: Path, out_dir: Path, token: str) -> Path:
    """Upload slice.pdf to MinerU Cloud batch API and download extracted zip."""
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    batch_req = {
        "enable_formula": True,
        "enable_table": True,
        "language": "en",
        "files": [{"name": slice_pdf.name, "is_ocr": False, "data_id": slice_pdf.stem}],
    }
    resp = requests.post(f"{MINERU_API_BASE}/file-urls/batch", headers=headers, json=batch_req, timeout=60)
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != 0:
        raise RuntimeError(f"MinerU 申请上传链接失败: {payload}")

    batch_id = payload["data"]["batch_id"]
    upload_url = payload["data"]["file_urls"][0]

    with slice_pdf.open("rb") as f:
        up = requests.put(upload_url, data=f, timeout=300)
        up.raise_for_status()

    print(f"[INFO] 已上传至 MinerU Cloud (batch_id={batch_id})，等待解析完成...")
    zip_url = None
    for _ in range(180):
        time.sleep(5)
        st = requests.get(
            f"{MINERU_API_BASE}/extract-results/batch/{batch_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )
        st.raise_for_status()
        data = st.json().get("data", {})
        items = data.get("extract_result") or []
        if not items:
            continue
        item = items[0]
        state = item.get("state")
        if state == "done":
            zip_url = item.get("full_zip_url")
            break
        if state == "failed":
            raise RuntimeError(f"MinerU 解析失败: {item.get('err_msg')}")
        print(f"  ... 状态: {state}")

    if not zip_url:
        raise TimeoutError("等待 MinerU 解析超时")

    zip_path = out_dir / "mineru_result.zip"
    with requests.get(zip_url, stream=True, timeout=300) as r:
        r.raise_for_status()
        with zip_path.open("wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)

    extract_dir = out_dir / "mineru_raw"
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(extract_dir)
    return extract_dir


def parse_with_mineru_cli(slice_pdf: Path, out_dir: Path) -> Path:
    """Invoke local mineru / magic-pdf CLI if installed."""
    exe = shutil.which("mineru") or shutil.which("magic-pdf")
    if not exe:
        raise RuntimeError("未找到本地 mineru 或 magic-pdf 命令")
    extract_dir = out_dir / "mineru_raw"
    extract_dir.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "-p", str(slice_pdf), "-o", str(extract_dir)]
    print(f"[INFO] 调用本地 MinerU: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)
    return extract_dir


def normalize_mineru_output(extract_dir: Path, page_map: list[dict], out_dir: Path) -> None:
    """Convert MinerU content_list.json into normalized raw.md + content_list.json."""
    candidates = list(extract_dir.rglob("*_content_list.json"))
    if not candidates:
        raise FileNotFoundError(f"在 {extract_dir} 中未找到 *_content_list.json")
    raw_items = load_json(candidates[0])

    local_to_orig = {p["local_page"]: p["orig_page"] for p in page_map}
    local_dims = {p["local_page"]: (p["width_pt"], p["height_pt"]) for p in page_map}

    normalized: list[dict] = []
    md_lines: list[str] = []
    references: list[dict] = []
    refs_placeholder_emitted = False
    fig_counter = 0
    eq_counter = 0
    last_orig_page = None

    for item in raw_items:
        btype = item.get("type", "text")
        # Skip running headers, footers, and page numbers so they never pollute translated text
        if btype in ("header", "footer", "page_number", "page_footnote"):
            continue

        local_page = int(item.get("page_idx", 0)) + 1
        orig_page = local_to_orig.get(local_page, local_page)
        if orig_page != last_orig_page:
            md_lines.append(f"\n<!-- orig_page:{orig_page} -->\n")
            last_orig_page = orig_page

        bbox = item.get("bbox")
        # MinerU v2 content_list uses 0-1000 normalized coordinates; convert to PDF pt if needed
        bbox_pt = None
        if isinstance(bbox, list) and len(bbox) == 4:
            w, h = local_dims.get(local_page, (595.0, 842.0))
            if max(bbox) <= 1000.0 and any(v > 1.0 for v in bbox):
                bbox_pt = [
                    round(bbox[0] / 1000.0 * w, 2),
                    round(bbox[1] / 1000.0 * h, 2),
                    round(bbox[2] / 1000.0 * w, 2),
                    round(bbox[3] / 1000.0 * h, 2),
                ]
            else:
                bbox_pt = [round(float(v), 2) for v in bbox]

        if btype in ("image", "chart"):
            fig_counter += 1
            fig_id = f"fig_{fig_counter:03d}"
            cap_list = item.get("image_caption") or item.get("img_caption") or item.get("chart_caption") or []
            foot_list = item.get("image_footnote") or item.get("img_footnote") or item.get("chart_footnote") or []
            caption_en = " ".join(cap_list).strip()
            footnote_en = " ".join(foot_list).strip()
            rec = {
                "type": "image",
                "source_type": btype,
                "fig_id": fig_id,
                "local_page": local_page,
                "orig_page": orig_page,
                "bbox_pt": bbox_pt,
                "caption_en": caption_en,
                "footnote_en": footnote_en,
                "mineru_img_path": item.get("img_path", ""),
            }
            normalized.append(rec)
            md_lines.append(f"\n[[FIG:{fig_id}]]\n")
            if caption_en:
                md_lines.append(f"[[CAP:{fig_id}]] {caption_en}\n")
        elif btype == "table":
            body = item.get("table_body", "").strip()
            caption = " ".join(item.get("table_caption") or []).strip()
            normalized.append(
                {
                    "type": "table",
                    "local_page": local_page,
                    "orig_page": orig_page,
                    "bbox_pt": bbox_pt,
                    "caption_en": caption,
                    "table_body": body,
                }
            )
            if caption:
                md_lines.append(f"\n**{caption}**\n")
            if body:
                md_lines.append(f"\n{body}\n")
        elif btype == "equation":
            eq = (item.get("text") or "").strip()
            eq_counter += 1
            eq_id = f"eq_{eq_counter:04d}"
            normalized.append(
                {
                    "type": "equation",
                    "eq_id": eq_id,
                    "local_page": local_page,
                    "orig_page": orig_page,
                    "bbox_pt": bbox_pt,
                    "text": eq,
                }
            )
            if eq:
                md_lines.append(f"\n<!-- eq:{eq_id} -->\n{eq}\n")
        elif btype == "code":
            code_body = (item.get("code_body") or item.get("text") or "").strip()
            code_cap = " ".join(item.get("code_caption") or []).strip()
            normalized.append(
                {
                    "type": "code",
                    "local_page": local_page,
                    "orig_page": orig_page,
                    "caption_en": code_cap,
                    "text": code_body,
                }
            )
            if code_cap:
                md_lines.append(f"\n**{code_cap}**\n")
            if code_body:
                if code_body.startswith("```"):
                    md_lines.append(f"\n{code_body}\n")
                else:
                    md_lines.append(f"\n```text\n{code_body}\n```\n")
        elif btype == "list":
            sub_type = item.get("sub_type")
            list_items = [str(x).strip() for x in (item.get("list_items") or []) if str(x).strip()]
            normalized.append(
                {
                    "type": "list",
                    "sub_type": sub_type,
                    "local_page": local_page,
                    "orig_page": orig_page,
                    "list_items": list_items,
                }
            )
            if sub_type == "ref_text":
                for r_txt in list_items:
                    references.append(
                        {
                            "ref_id": f"ref_{len(references) + 1:03d}",
                            "orig_page": orig_page,
                            "text": r_txt,
                        }
                    )
                if not refs_placeholder_emitted:
                    md_lines.append("\n[[REFERENCES]]\n")
                    refs_placeholder_emitted = True
            elif list_items:
                md_lines.append("\n" + "\n".join(f"- {li}" for li in list_items) + "\n")
        else:
            txt = (item.get("text") or "").strip()
            level = item.get("text_level")
            normalized.append(
                {
                    "type": "text",
                    "local_page": local_page,
                    "orig_page": orig_page,
                    "text_level": level,
                    "text": txt,
                }
            )
            if txt:
                prefix = "#" * min(int(level), 6) + " " if level else ""
                md_lines.append(f"\n{prefix}{txt}\n")

    save_json(out_dir / "content_list.json", normalized)
    if references:
        save_json(out_dir / "references.json", references)
        print(f"[OK] 提取到 {len(references)} 条原版参考文献（免翻译原样保留）-> {out_dir / 'references.json'}")
    (out_dir / "raw.md").write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")


def parse_fallback_local(slice_pdf: Path, page_map: list[dict], out_dir: Path) -> None:
    """Zero-API local fallback via PyMuPDF (for quick pipeline testing without MinerU)."""
    local_to_orig = {p["local_page"]: p["orig_page"] for p in page_map}
    normalized: list[dict] = []
    md_lines: list[str] = []
    fig_counter = 0

    with fitz.open(slice_pdf) as doc:
        for local_idx, page in enumerate(doc, start=1):
            orig_page = local_to_orig.get(local_idx, local_idx)
            md_lines.append(f"\n<!-- orig_page:{orig_page} -->\n")

            # Collect text and image blocks sorted by reading order (top-to-bottom)
            blocks = page.get_text("dict")["blocks"]
            blocks.sort(key=lambda b: (round(b["bbox"][1], 1), round(b["bbox"][0], 1)))

            for blk in blocks:
                bbox = [round(v, 2) for v in blk["bbox"]]
                if blk["type"] == 1:  # Image block
                    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
                    if w < 24 or h < 24:
                        continue
                    fig_counter += 1
                    fig_id = f"fig_{fig_counter:03d}"
                    normalized.append(
                        {
                            "type": "image",
                            "fig_id": fig_id,
                            "local_page": local_idx,
                            "orig_page": orig_page,
                            "bbox_pt": bbox,
                            "caption_en": "",
                            "footnote_en": "",
                        }
                    )
                    md_lines.append(f"\n[[FIG:{fig_id}]]\n")
                elif blk["type"] == 0:  # Text block
                    lines = []
                    for ln in blk.get("lines", []):
                        line_txt = "".join(sp.get("text", "") for sp in ln.get("spans", [])).strip()
                        if line_txt:
                            lines.append(line_txt)
                    txt = " ".join(lines).strip()
                    if not txt:
                        continue
                    normalized.append(
                        {"type": "text", "local_page": local_idx, "orig_page": orig_page, "text": txt}
                    )
                    md_lines.append(f"\n{txt}\n")

    save_json(out_dir / "content_list.json", normalized)
    (out_dir / "raw.md").write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="使用 MinerU（或本地回退模式）解析切分后的 PDF")
    parser.add_argument("--book", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument(
        "--mode",
        choices=["auto", "cloud", "cli", "fallback-local"],
        default="auto",
        help="解析模式：auto 优先 MinerU Cloud API，其次本地 mineru CLI，否则提示使用 fallback-local",
    )
    args = parser.parse_args()

    work = job_dir(args.book, args.job)
    meta = load_json(work / "job.json")
    slice_pdf = work / meta["slice_pdf"]
    out_dir = work / "parsed"
    out_dir.mkdir(parents=True, exist_ok=True)

    token = os.environ.get("MINERU_TOKEN", "").strip()
    mode = args.mode
    if mode == "auto":
        if token:
            mode = "cloud"
        elif shutil.which("mineru") or shutil.which("magic-pdf"):
            mode = "cli"
        else:
            raise RuntimeError(
                "未检测到 MINERU_TOKEN 环境变量或本地 mineru CLI。\n"
                "请设置 export MINERU_TOKEN=<你的token>，或临时加 --mode fallback-local 进行本地快速测试。"
            )

    if mode == "cloud":
        if not token:
            raise RuntimeError("cloud 模式需要设置 MINERU_TOKEN 环境变量")
        extract_dir = parse_with_mineru_cloud(slice_pdf, out_dir, token)
        normalize_mineru_output(extract_dir, meta["page_map"], out_dir)
    elif mode == "cli":
        extract_dir = parse_with_mineru_cli(slice_pdf, out_dir)
        normalize_mineru_output(extract_dir, meta["page_map"], out_dir)
    else:
        print("[WARN] 使用 PyMuPDF 本地回退模式（复杂公式和表格建议仍使用 MinerU）")
        parse_fallback_local(slice_pdf, meta["page_map"], out_dir)

    print(f"[OK] 解析完成 -> {out_dir / 'raw.md'}")
    print(f"[OK] 结构清单 -> {out_dir / 'content_list.json'}")


if __name__ == "__main__":
    main()
