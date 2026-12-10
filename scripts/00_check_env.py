#!/usr/bin/env python3
"""Step 0: Cross-platform environment health check, PDF inspector & Mode B API tester.

Usage:
  python scripts/00_check_env.py
  python scripts/00_check_env.py --inspect /path/to/paper_or_book.pdf
  python scripts/00_check_env.py --test-api
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from common import LOADED_ENV_FILES, PROJECT_ROOT, USER_CONFIG_ENV, find_cjk_font, get_llm_config


def check_browser() -> str | None:
    sys_name = platform.system()
    cands: list[str] = []
    if sys_name == "Darwin":
        cands = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    elif sys_name == "Windows":
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        cands = [
            rf"{pf}\Google\Chrome\Application\chrome.exe",
            rf"{pf86}\Google\Chrome\Application\chrome.exe",
            rf"{local}\Google\Chrome\Application\chrome.exe",
            rf"{pf86}\Microsoft\Edge\Application\msedge.exe",
            rf"{pf}\Microsoft\Edge\Application\msedge.exe",
        ]
    else:
        cands = ["google-chrome", "chromium", "chromium-browser", "microsoft-edge"]

    for c in cands:
        if Path(c).is_file():
            return c
        found = shutil.which(c)
        if found:
            return found
    return None


def check_xelatex() -> tuple[str | None, list[str]]:
    exe = shutil.which("xelatex")
    if not exe and platform.system() == "Darwin":
        mac_tex = Path("/Library/TeX/texbin/xelatex")
        if mac_tex.is_file():
            exe = str(mac_tex)
    if not exe:
        return None, []
    kpse = shutil.which("kpsewhich") or (
        "/Library/TeX/texbin/kpsewhich" if Path("/Library/TeX/texbin/kpsewhich").is_file() else None
    )
    missing_pkgs: list[str] = []
    if kpse:
        for pkg in ("ctexbook.cls", "pdfpages.sty", "booktabs.sty", "longtable.sty", "tcolorbox.sty", "tikz.sty", "needspace.sty"):
            r = subprocess.run([kpse, pkg], capture_output=True, text=True)
            if r.returncode != 0:
                missing_pkgs.append(pkg)
    return exe, missing_pkgs


def run_env_check() -> None:
    sys_name = platform.system()
    print("=" * 68)
    print(f"  trans-folio v1.0 环境体检  |  OS: {sys_name} ({platform.machine()})")
    print("=" * 68)

    # 1. Python & packages
    print(f"[INFO] Python: {sys.version.split()[0]} ({sys.executable})")
    uv_bin = shutil.which("uv")
    print(f"[{'OK  ' if uv_bin else 'INFO'}] uv: {uv_bin or '未安装（可使用标准 python -m venv）'}")

    missing_py: list[str] = []
    for mod, pkg in [
        ("pymupdf", "pymupdf"),
        ("PIL", "pillow"),
        ("openai", "openai"),
        ("requests", "requests"),
        ("markdown", "markdown"),
    ]:
        try:
            __import__(mod)
            print(f"[OK  ] Python 包 {pkg}")
        except Exception:
            missing_py.append(pkg)
            print(f"[MISS] Python 包 {pkg}（缺失）")

    # 2. OCR engine
    ocr_ok = False
    if sys_name == "Darwin":
        swiftc = shutil.which("swiftc")
        macos_bin = PROJECT_ROOT / "scripts" / "macos_ocr"
        if macos_bin.is_file():
            print(f"[OK  ] OCR 后端: macOS 原生 Vision（已编译: {macos_bin.name}）")
            ocr_ok = True
        elif swiftc:
            print("[OK  ] OCR 后端: macOS 原生 Vision（首次运行将自动编译 scripts/macos_ocr）")
            ocr_ok = True
    try:
        __import__("rapidocr_onnxruntime")
        print("[OK  ] OCR 后端: rapidocr-onnxruntime（跨平台可用）")
        ocr_ok = True
    except Exception:
        if not ocr_ok:
            print("[WARN] OCR 后端: 未检测到 rapidocr-onnxruntime（图内就地贴标需要安装 requirements-ocr.txt）")

    # 3. CJK Font
    cjk_font = find_cjk_font()
    print(f"[{'OK  ' if cjk_font else 'WARN'}] 中文字体: {cjk_font or '未自动找到常见系统字体，请安装 Noto Sans CJK / 微软雅黑 / 苹方'}")

    # 4. XeLaTeX (Full publication mode)
    xelatex, missing_tex = check_xelatex()
    if xelatex and not missing_tex:
        print(f"[OK  ] 出版级引擎 (XeLaTeX): {xelatex}（核心宏包齐全）")
    elif xelatex:
        print(f"[WARN] 出版级引擎 (XeLaTeX): {xelatex}，缺少宏包: {', '.join(missing_tex)}")
    else:
        print("[WARN] 出版级引擎 (XeLaTeX): 未安装（可使用轻量化模式 `--engine light`，或安装 TeX Live / MacTeX / MiKTeX）")

    # 5. Browser (Lightweight Markdown/HTML mode)
    browser = check_browser()
    print(f"[{'OK  ' if browser else 'WARN'}] 轻量化引擎 (Chrome/Edge): {browser or '未检测到（轻量化模式需要安装 Chrome 或 Edge）'}")

    # 6. .env & API keys
    env_str = ", ".join(str(p) for p in LOADED_ENV_FILES) if LOADED_ENV_FILES else "无"
    print(f"[INFO] 已加载 .env 文件: {env_str}")
    print(f"[INFO] 支持的隐藏配置路径: {PROJECT_ROOT / '.env'} 或 {USER_CONFIG_ENV}")

    has_mineru = bool(os.environ.get("MINERU_TOKEN", "").strip())
    if has_mineru:
        print("[OK  ] MINERU_TOKEN: 已配置（可使用高精度 MinerU Cloud 解析）")
    else:
        print("[WARN] MINERU_TOKEN: 未配置（强烈建议在 https://mineru.net 免费申请并写入 .env；暂未配置可加 --mode fallback-local 试跑）")

    has_llm = bool(
        (os.environ.get("LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    )
    if has_llm:
        model = os.environ.get("LLM_MODEL") or os.environ.get("DEEPSEEK_MODEL") or "deepseek-flash"
        print(f"[OK  ] 模式 B 外部 LLM API Key: 已配置（模型: {model}）")
    else:
        print("[INFO] 模式 B 外部 LLM API Key: 未配置（模式 A 默认直接使用当前 Agent 模型，无需配置）")

    # Summary & actionable hints
    print("-" * 68)
    if missing_py:
        print(f"-> 建议先安装 Python 依赖: pip install -r {PROJECT_ROOT / 'requirements.txt'}")
    if not ocr_ok:
        print(f"-> 建议安装跨平台 OCR 依赖: pip install -r {PROJECT_ROOT / 'requirements-ocr.txt'}")
    if not xelatex and browser:
        print("-> 当前无 XeLaTeX，推荐直接使用轻量化模式: `06_build_light_pdf.py`（无需装 4GB TeX Live）")
    elif xelatex and not missing_tex:
        print("-> 环境已就绪！默认推荐 XeLaTeX 出版级模式（06_build_tex.py），也可按需选用轻量化模式（06_build_light_pdf.py）。")
    print("=" * 68)


def inspect_pdf(pdf_path: Path) -> None:
    import pymupdf

    if not pdf_path.is_file():
        raise FileNotFoundError(f"找不到目标 PDF: {pdf_path}")

    with pymupdf.open(pdf_path) as doc:
        total_pages = len(doc)
        toc = doc.get_toc()
        lvl1 = [t for t in toc if t[0] == 1 and not str(t[1]).lower().startswith(("list of ", "contents"))]

        # Sample up to 20 pages evenly to detect single vs double column and estimate chars/images
        sample_idxs = sorted(set(int(i * (total_pages - 1) / max(1, min(total_pages, 20) - 1)) for i in range(min(total_pages, 20))))
        two_col_votes = 0
        total_chars_sample = 0
        total_imgs = 0
        for i in range(total_pages):
            total_imgs += len(doc[i].get_images())
        for idx in sample_idxs:
            page = doc[idx]
            w, h = page.rect.width, page.rect.height
            total_chars_sample += len(page.get_text())
            left_cnt = 0
            right_cnt = 0
            for b in page.get_text("blocks"):
                if b[1] < 55 or b[3] > h - 55 or b[6] != 0:
                    continue
                bw = b[2] - b[0]
                if 0.20 * w <= bw <= 0.48 * w:
                    if b[2] <= 0.54 * w:
                        left_cnt += 1
                    elif b[0] >= 0.46 * w:
                        right_cnt += 1
            if left_cnt >= 2 and right_cnt >= 2:
                two_col_votes += 1

        is_two_col = two_col_votes >= max(2, len(sample_idxs) // 3)
        est_chars = int(total_chars_sample / max(1, len(sample_idxs)) * total_pages)
        est_tokens_m = (est_chars / 3.5) / 1_000_000.0
        # Rough DeepSeek-Flash off-peak / peak cost estimate (RMB)
        est_rmb_off = est_tokens_m * (1.0 + 4.0) + (total_imgs * 0.002 * 1.0)
        est_rmb_peak = est_rmb_off * 2.0

        print("=" * 68)
        print(f"  PDF 预检报告: {pdf_path.name}")
        print("=" * 68)
        print(f"  总页数       : {total_pages} 页（体积 {pdf_path.stat().st_size / (1024*1024):.2f} MB）")
        print(f"  版面结构     : {'双栏排版（论文/期刊风格）' if is_two_col else '单栏排版（书籍/手册风格）'} -> 将自动重排为 A4 竖向单栏")
        print(f"  原生 PDF 书签: {'有（共 ' + str(len(toc)) + ' 条，其中一级章 ' + str(len(lvl1)) + ' 个）' if toc else '无（将自动启用字号聚类 + 编号校验兜底）'}")
        print(f"  嵌入位图计数 : 约 {total_imgs} 处（含图标/页眉图，实际插图通常略少）")
        print(f"  估算文本量   : 约 {est_chars:,} 字符")
        if total_pages > 120:
            chunks = (total_pages + 119) // 120
            print(f"  分卷建议     : 页数超过 120 页，强烈建议按章拆分为约 {chunks} 卷（part1..part{chunks}）分批解析翻译后合并编译")
        else:
            print("  分卷建议     : 页数适中，可直接单任务整本运行")
        print(f"  模式 A 费用  : 0 元额外 API 费用（直接使用当前 Agent 模型）")
        print(f"  模式 B 参考  : 若使用 DeepSeek-Flash，预估约 ¥{max(0.05, est_rmb_off):.2f}（空闲）~ ¥{max(0.10, est_rmb_peak):.2f}（高峰）")
        print("=" * 68)


def test_api() -> None:
    from openai import OpenAI

    api_key, base_url, model = get_llm_config(vision=False)
    print(f"[RUN ] 测试模式 B API 连通性: base_url={base_url}, model={model} ...")
    client = OpenAI(api_key=api_key, base_url=base_url)
    resp = client.chat.completions.create(
        model=model,
        max_tokens=16,
        temperature=0,
        messages=[{"role": "user", "content": "Reply with OK only."}],
    )
    reply = (resp.choices[0].message.content or "").strip()
    print(f"[OK  ] API 连通成功！模型回复: {reply!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description="trans-folio v1.0 环境体检、PDF 预检与模式 B API 连通测试")
    parser.add_argument("--inspect", default="", help="预检指定 PDF（页数、单/双栏、书签、分卷与费用估算）")
    parser.add_argument("--test-api", action="store_true", help="测试模式 B 外部 LLM API 连通性")
    args = parser.parse_args()

    run_env_check()
    if args.inspect:
        inspect_pdf(Path(args.inspect).expanduser().resolve())
    if args.test_api:
        test_api()


if __name__ == "__main__":
    main()
