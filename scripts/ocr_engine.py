#!/usr/bin/env python3
"""Cross-platform OCR engine for pixel-accurate figure text localization.

Backends:
- vision   (macOS default): Apple Vision framework via native Swift CLI `scripts/macos_ocr`
- rapidocr (Windows/Linux default): `rapidocr-onnxruntime` (pure pip, CPU-fast)
- auto     (default): Vision on macOS (falls back to RapidOCR), RapidOCR on Windows/Linux
"""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

from common import PROJECT_ROOT, job_dir, load_json, save_json


def _ensure_macos_ocr_binary() -> Path | None:
    bin_path = PROJECT_ROOT / "scripts" / "macos_ocr"
    swift_src = PROJECT_ROOT / "scripts" / "macos_ocr.swift"
    if bin_path.is_file():
        return bin_path
    swiftc = shutil.which("swiftc")
    if swiftc and swift_src.is_file():
        print("[INFO] 首次运行：正在编译 macOS 原生 Vision OCR 工具 scripts/macos_ocr ...")
        r = subprocess.run([swiftc, "-O", str(swift_src), "-o", str(bin_path)], capture_output=True, text=True)
        if r.returncode == 0 and bin_path.is_file():
            return bin_path
        print(f"[WARN] swiftc 编译失败，将回退至 RapidOCR: {r.stderr[:200]}")
    return None


def _run_vision_batch(figures_dir: Path, out_json: Path) -> dict[str, list[dict[str, Any]]] | None:
    bin_path = _ensure_macos_ocr_binary()
    if not bin_path:
        return None
    proc = subprocess.run([str(bin_path), "--batch", str(figures_dir), str(out_json)], capture_output=True, text=True)
    if proc.returncode == 0 and out_json.is_file():
        return load_json(out_json)
    print(f"[WARN] macOS Vision OCR 执行失败（可能受沙箱限制）: {(proc.stderr or proc.stdout).strip()[:200]}")
    return None


def _run_rapidocr_batch(figures_dir: Path, out_json: Path) -> dict[str, list[dict[str, Any]]]:
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        raise RuntimeError(
            "未安装 rapidocr-onnxruntime。Windows/Linux 请先运行:\n"
            f"  pip install -r {PROJECT_ROOT / 'requirements-ocr.txt'}"
        ) from exc

    engine = RapidOCR()
    mapping: dict[str, list[dict[str, Any]]] = {}
    pngs = sorted(p for p in figures_dir.iterdir() if p.suffix.lower() == ".png")
    for p in pngs:
        result, _ = engine(str(p))
        boxes: list[dict[str, Any]] = []
        if result:
            for item in result:
                poly, text, conf = item[0], str(item[1]), float(item[2])
                xs = [pt[0] for pt in poly]
                ys = [pt[1] for pt in poly]
                boxes.append(
                    {
                        "text": text,
                        "confidence": round(conf, 4),
                        "x1": int(round(min(xs))),
                        "y1": int(round(min(ys))),
                        "x2": int(round(max(xs))),
                        "y2": int(round(max(ys))),
                    }
                )
        boxes.sort(key=lambda b: (b["y1"] // 12, b["x1"]))
        mapping[p.name] = boxes
    save_json(out_json, mapping)
    print(f"[OK] RapidOCR 批量识别完成（{len(pngs)} 张图）-> {out_json}")
    return mapping


def run_batch_ocr(figures_dir: Path, out_json: Path, backend: str = "auto") -> dict[str, list[dict[str, Any]]]:
    sys_name = platform.system()
    if backend == "vision" or (backend == "auto" and sys_name == "Darwin"):
        res = _run_vision_batch(figures_dir, out_json)
        if res is not None:
            print(f"[OK] macOS Vision OCR 批量识别完成 -> {out_json}")
            return res
        if backend == "vision":
            raise RuntimeError("macOS Vision OCR 执行失败（在沙箱环境下请申请沙箱外运行该命令，或改用 --ocr rapidocr）。")
        print("[INFO] 正在自动回退至 RapidOCR ...")
    return _run_rapidocr_batch(figures_dir, out_json)


def main() -> None:
    parser = argparse.ArgumentParser(description="跨平台图内文字像素级 OCR 定位（macOS Vision / RapidOCR）")
    parser.add_argument("--book", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument("--backend", choices=["auto", "vision", "rapidocr"], default="auto")
    parser.add_argument("--force", action="store_true", help="忽略已有 figures_ocr.json 重新识别")
    args = parser.parse_args()

    work = job_dir(args.book, args.job)
    out_json = work / "figures_ocr.json"
    if out_json.is_file() and not args.force:
        print(f"[SKIP] 已有 OCR 缓存 -> {out_json}")
        return
    run_batch_ocr(work / "figures", out_json, backend=args.backend)


if __name__ == "__main__":
    main()
