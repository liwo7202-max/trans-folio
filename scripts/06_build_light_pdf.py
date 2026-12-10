#!/usr/bin/env python3
"""Step 6 (Lightweight Mode): Render pure-Chinese (default) or English-above-Chinese bilingual
Markdown into a standardized A4 portrait HTML document and export to PDF via local Chrome/Edge.

Designed for users who do not want to install a 4GB TeX Live / MacTeX distribution while keeping
consistent typography with XeLaTeX mode:
- A4 portrait, 20mm top/bottom & 19mm left/right margins, 12pt (小四) body text, 1.65 line-height
- Preserves original PDF cover page (high-DPI PNG + Chinese title banner)
- Auto-generated clickable Chinese Table of Contents & List of Figures
- Uses zero-occlusion annotated figures (figures_annotated/) with recovered original figure numbers
- Uses 300 DPI lossless original equation crops (equations_png/) for pure-math display equations
- Verbatim sequentially numbered References ([1] ...) with clickable in-text citation jumps
- Supports `--bilingual` (English above in 10.5pt slate-gray, Chinese below in 12pt dark text;
  equations may appear in both blocks, figures & tables appear once)
"""

from __future__ import annotations

import argparse
import html
import re
import subprocess
from pathlib import Path
from typing import Any

import markdown
import pymupdf

from common import job_dir, load_json
from equation_bank import EquationBankBuilder
from importlib import import_module

# Reuse battle-tested helpers from 00_check_env and 06_build_tex
_env_mod = import_module("00_check_env")
_tex_mod = import_module("06_build_tex")


LIGHT_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{title}</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 20mm 19mm 20mm 19mm;
  }}
  @page :first {{
    margin: 0;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "Songti SC", "PingFang SC", "Microsoft YaHei", "Noto Serif CJK SC", "Noto Sans CJK SC", serif;
    font-size: 12pt;
    line-height: 1.65;
    color: #0f172a;
    margin: 0;
    padding: 0;
  }}
  .cover-page {{
    position: relative;
    width: 210mm;
    height: 297mm;
    overflow: hidden;
    page-break-after: always;
    break-after: page;
    background: #ffffff;
  }}
  .cover-page img {{
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }}
  .cover-banner {{
    position: absolute;
    left: 0; right: 0; bottom: 0;
    height: 24mm;
    background: #1d4ed8;
    color: #ffffff;
    padding: 4mm 16mm;
    font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  }}
  .cover-banner h1 {{
    margin: 0 0 2mm 0;
    font-size: 17pt;
    font-weight: 700;
    color: #ffffff;
    border: none;
    padding: 0;
  }}
  .cover-banner .sub {{
    font-size: 10pt;
    opacity: 0.9;
  }}
  .toc-page {{
    page-break-after: always;
    break-after: page;
  }}
  .toc-title {{
    font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
    font-size: 18pt;
    font-weight: 700;
    margin: 0 0 12pt 0;
    color: #0f172a;
  }}
  .toc-list {{
    list-style: none;
    padding: 0;
    margin: 0;
    font-size: 11pt;
    line-height: 1.75;
  }}
  .toc-list a {{
    color: #1d4ed8;
    text-decoration: none;
  }}
  .toc-chapter {{ font-weight: 700; margin-top: 6pt; }}
  .toc-section {{ padding-left: 1.4em; }}
  .toc-subsection {{ padding-left: 2.8em; font-size: 10.2pt; }}

  h1, h2, h3, h4, .subhead {{
    font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
    color: #0f172a;
    page-break-after: avoid;
    break-after: avoid;
  }}
  h1.chapter {{
    font-size: 18pt;
    margin: 18pt 0 10pt 0;
    padding-bottom: 4pt;
    border-bottom: 1.2pt solid #cbd5e1;
    page-break-before: always;
    break-before: page;
  }}
  h1.chapter.first-chapter {{
    page-break-before: auto;
    break-before: auto;
  }}
  h2.section {{ font-size: 14.5pt; margin: 14pt 0 6pt 0; }}
  h3.subsection {{ font-size: 12.5pt; margin: 11pt 0 4pt 0; }}
  h4.subsubsection {{ font-size: 11.5pt; margin: 8pt 0 3pt 0; color: #334155; }}
  .subhead {{ font-size: 11.8pt; font-weight: 700; margin: 10pt 0 4pt 0; }}

  p {{ margin: 0.5em 0; text-align: justify; }}
  ul, ol {{ margin: 0.45em 0 0.55em 1.5em; padding: 0; }}
  li {{ margin: 0.2em 0; }}

  .en-block {{
    font-family: Georgia, "Times New Roman", serif;
    font-size: 10.5pt;
    line-height: 1.52;
    color: #475569;
    margin: 0.6em 0 0.25em 0;
    padding-left: 9pt;
    border-left: 2pt solid #cbd5e1;
  }}
  .en-block p {{ margin: 0.3em 0; }}

  code {{
    font-family: "SF Mono", Menlo, Consolas, monospace;
    font-size: 10.5pt;
    background: #f1f5f9;
    padding: 1pt 3.5pt;
    border-radius: 3pt;
    color: #0f172a;
    word-break: break-word;
  }}
  pre {{
    background: #f8fafc;
    border: 1pt solid #e2e8f0;
    border-radius: 4pt;
    padding: 8pt 10pt;
    font-size: 9.5pt;
    line-height: 1.45;
    white-space: pre-wrap;
    word-break: break-word;
    break-inside: avoid;
  }}
  pre code {{ background: transparent; padding: 0; }}

  blockquote {{
    margin: 0.8em 0;
    padding: 7pt 10pt;
    border-left: 3pt solid #2563eb;
    background: #eff6ff;
    color: #1e3a8a;
    font-size: 11pt;
    break-inside: avoid;
  }}

  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 0.9em 0;
    font-size: 10.5pt;
    line-height: 1.45;
    border-top: 1.4pt solid #0f172a;
    border-bottom: 1.4pt solid #0f172a;
  }}
  th, td {{
    padding: 4.5pt 6pt;
    vertical-align: top;
    text-align: left;
    border-bottom: 0.5pt solid #cbd5e1;
    word-break: break-word;
  }}
  th {{
    font-weight: 700;
    border-bottom: 1pt solid #334155;
    background: #f8fafc;
  }}

  .figure-block {{
    margin: 10pt 0;
    text-align: center;
    break-inside: avoid;
    page-break-inside: avoid;
  }}
  .figure-block img {{
    max-width: 96%;
    max-height: 165mm;
    width: auto;
    height: auto;
    display: block;
    margin: 0 auto 5pt auto;
  }}
  .figure-caption {{
    font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
    font-size: 10.8pt;
    color: #475569;
    font-weight: 600;
  }}

  .eq-block {{
    margin: 7pt 0;
    text-align: center;
    break-inside: avoid;
  }}
  .eq-block img {{
    max-width: 98%;
    max-height: 110mm;
    width: auto;
    height: auto;
    display: inline-block;
  }}
  .eq-block.narrow img {{
    max-width: 64%;
  }}
  .eq-fallback {{
    font-family: "Times New Roman", serif;
    font-style: italic;
    padding: 4pt 8pt;
    background: #f8fafc;
    border-radius: 3pt;
    display: inline-block;
  }}

  a.cite-link {{
    color: #1d4ed8;
    text-decoration: none;
  }}
  .ref-list {{
    font-size: 10.5pt;
    line-height: 1.5;
  }}
  .ref-item {{
    padding-left: 2.5em;
    text-indent: -2.5em;
    margin-bottom: 5pt;
    text-align: left;
  }}
  .ref-num {{
    color: #1d4ed8;
    font-weight: 700;
    display: inline-block;
    width: 2.5em;
    text-indent: 0;
  }}
</style>
</head>
<body>
{cover_html}
{toc_html}
{body_html}
</body>
</html>
"""


def md_inline_to_html(text: str) -> str:
    rendered = markdown.markdown(text, extensions=["tables", "fenced_code"])
    return rendered


def link_citations_html(html_str: str, references: list[dict[str, Any]]) -> str:
    """Turn Author-Year & [N] citations into clickable <a href='#ref_XXX'> links in HTML."""
    if not references:
        return html_str
    linker = _tex_mod.CitationLinker(references)
    # Apply only outside HTML tags
    parts = re.split(r"(<[^>]+>)", html_str)
    out: list[str] = []
    for seg in parts:
        if seg.startswith("<"):
            out.append(seg)
            continue
        # Handle Author-Year parenthetical groups
        def repl_paren(m: re.Match) -> str:
            op, inner, cp = m.groups()
            clauses = re.split(r"([;；])", inner)
            res = []
            for ch in clauses:
                if ch in (";", "；"):
                    res.append(ch)
                    continue
                m_c = re.match(
                    r"^(\s*)([A-Za-z][A-Za-z0-9\s.\-&'，,与和等]{1,55}?)\s*[,，]\s*((?:19|20)\d{2}[a-z]?)(\s*)$",
                    ch,
                )
                if m_c:
                    lead, auth, yr, trail = m_c.groups()
                    rid = linker.lookup(auth, yr)
                    if rid:
                        num = linker.ref_num[rid]
                        res.append(f'{lead}<a class="cite-link" href="#{rid}">[{num}] {ch.strip()}</a>{trail}')
                        continue
                res.append(ch)
            return op + "".join(res) + cp

        seg = linker.PAREN_CITE_RE.sub(repl_paren, seg)
        out.append(seg)
    return "".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="轻量化模式（免 TeX Live）：Markdown -> 规范 A4 HTML -> Chrome/Edge PDF")
    parser.add_argument("--book", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument("--title", default="", help="中文封面标题")
    parser.add_argument("--bilingual", action="store_true", help="开启中英对照输出（英文在上、中文在下；图表只显示一次）")
    parser.add_argument("--no-cover", action="store_true", help="不嵌入原书封面")
    parser.add_argument("--raw-figures", action="store_true", help="使用原始裁切图而非图内标注图")
    parser.add_argument("--html-only", action="store_true", help="仅导出 HTML 不调用浏览器生成 PDF")
    args = parser.parse_args()

    work = job_dir(args.book, args.job)
    meta = load_json(work / "job.json")
    manifest = {row["fig_id"]: row for row in load_json(work / "figures_manifest.json")}
    ann_path = work / "figure_annotations.json"
    annotations = load_json(ann_path) if ann_path.is_file() else {}

    draft_path = work / "translated_draft.md"
    if not draft_path.is_file():
        draft_path = work / "translated.md"
    if not draft_path.is_file():
        raise FileNotFoundError(f"未找到译文文件 {work / 'translated_draft.md'}")
    md_text = draft_path.read_text(encoding="utf-8")

    zh_title = args.title or f"{args.book}（中文译本）"
    pages_spec = meta.get("pages_spec", "")
    subtitle = f"trans-folio 轻量化精译版 · 对应原书页码：{pages_spec}" if pages_spec else "trans-folio 轻量化精译版"

    src_pdf = Path(meta.get("source_pdf", ""))
    cover_html = ""
    if not args.no_cover and src_pdf.is_file():
        with pymupdf.open(src_pdf) as doc:
            if len(doc) >= 1:
                doc[0].get_pixmap(dpi=200).save(work / "cover_light.png")
                cover_html = (
                    '<div class="cover-page">'
                    '<img src="cover_light.png" alt="cover" />'
                    f'<div class="cover-banner"><h1>{html.escape(zh_title)}</h1>'
                    f'<div class="sub">{html.escape(subtitle)}</div></div>'
                    "</div>"
                )

    toc_oracle = _tex_mod.PdfTocOracle(src_pdf if src_pdf.is_file() else None)
    orig_fig_caps = _tex_mod.load_original_figure_captions(work, manifest, src_pdf if src_pdf.is_file() else None)
    references = _tex_mod.load_references(work)
    eq_bank = EquationBankBuilder(work, src_pdf, export_pngs=True, allow_reuse=args.bilingual) if src_pdf.is_file() else None

    # Strip issues and extract [[CAP:...]]
    text = re.sub(r"(?m)^\[\[ISSUE:\s*(.+?)\]\]\s*$", "", md_text)
    cap_map: dict[str, str] = {}
    text = re.sub(r"(?m)^\[\[CAP:(fig_\d+)\]\]\s*(.+)$", lambda m: (cap_map.__setitem__(m.group(1), m.group(2).strip()) or ""), text)

    lines = text.splitlines()
    n = len(lines)
    i = 0
    cur_orig_page: int | None = None
    pending_eq_id: str | None = None
    body_parts: list[str] = []
    toc_entries: list[tuple[str, str, str]] = []  # (level, anchor_id, text)
    lof_entries: list[tuple[str, str]] = []
    first_chapter = True
    refs_emitted = False

    def render_refs_html() -> str:
        if not references:
            return ""
        items = ['<div class="ref-list">']
        for idx_r, r in enumerate(references, start=1):
            rid = r["ref_id"]
            items.append(
                f'<div class="ref-item" id="{rid}"><span class="ref-num">[{idx_r}]</span>{html.escape(r["text"])}</div>'
            )
        items.append("</div>")
        return "\n".join(items)

    def render_eq_html(math_body: str, eq_hint: str | None) -> str:
        vec = eq_bank.try_embed_equation(cur_orig_page, math_body, eq_id_hint=eq_hint) if eq_bank else None
        if vec and vec.get("png_rel"):
            cls = "eq-block narrow" if vec.get("is_narrow") else "eq-block"
            return f'<div class="{cls}"><img src="{vec["png_rel"]}" alt="equation" /></div>'
        return f'<div class="eq-block"><span class="eq-fallback">{html.escape(math_body)}</span></div>'

    while i < n:
        raw = lines[i]
        s = raw.strip()
        if not s:
            i += 1
            continue

        m_p = re.match(r"<!--\s*orig_page:(\d+)\s*-->", s)
        if m_p:
            cur_orig_page = int(m_p.group(1))
            i += 1
            continue
        m_e = re.match(r"<!--\s*eq:(eq_\d+)\s*-->", s)
        if m_e:
            pending_eq_id = m_e.group(1)
            i += 1
            continue

        # Bilingual :::en ... ::: block
        if s == ":::en":
            en_buf: list[str] = []
            i += 1
            while i < n and lines[i].strip() != ":::":
                en_buf.append(lines[i])
                i += 1
            i += 1  # skip closing :::
            if args.bilingual and en_buf:
                # Render equations inside :::en cleanly if present
                en_chunks: list[str] = []
                k = 0
                while k < len(en_buf):
                    es = en_buf[k].strip()
                    if es.startswith("$$"):
                        eb = []
                        if es != "$$" and es.endswith("$$") and len(es) > 4:
                            mb = es[2:-2].strip()
                            k += 1
                        else:
                            if len(es) > 2:
                                eb.append(es[2:])
                            k += 1
                            while k < len(en_buf) and not en_buf[k].strip().endswith("$$"):
                                eb.append(en_buf[k])
                                k += 1
                            if k < len(en_buf):
                                if len(en_buf[k].strip()) > 2:
                                    eb.append(en_buf[k].strip()[:-2])
                                k += 1
                            mb = "\n".join(eb).strip()
                        en_chunks.append(render_eq_html(mb, None))
                    else:
                        p_lines = []
                        while k < len(en_buf) and not en_buf[k].strip().startswith("$$"):
                            p_lines.append(en_buf[k])
                            k += 1
                        en_chunks.append(md_inline_to_html("\n".join(p_lines)))
                body_parts.append('<div class="en-block">' + "\n".join(en_chunks) + "</div>")
            continue

        if s == "[[REFERENCES]]":
            if references and not refs_emitted:
                body_parts.append(render_refs_html())
                refs_emitted = True
            i += 1
            continue

        if s.startswith("$$"):
            mb_lines = []
            if s != "$$" and s.endswith("$$") and len(s) > 4:
                math_body = s[2:-2].strip()
                i += 1
            else:
                if len(s) > 2:
                    mb_lines.append(s[2:])
                i += 1
                while i < n and not lines[i].strip().endswith("$$"):
                    mb_lines.append(lines[i])
                    i += 1
                if i < n:
                    if len(lines[i].strip()) > 2:
                        mb_lines.append(lines[i].strip()[:-2])
                    i += 1
                math_body = "\n".join(mb_lines).strip()
            body_parts.append(render_eq_html(math_body, pending_eq_id))
            pending_eq_id = None
            continue

        m_fig = re.fullmatch(r"\[\[FIG:(fig_\d+)\]\]", s)
        if m_fig:
            fig_id = m_fig.group(1)
            fig = manifest.get(fig_id)
            if fig:
                ann_png = work / "figures_annotated" / f"{fig_id}.png"
                raw_png = work / fig.get("png_path", f"figures/{fig_id}.png")
                chosen = ann_png if (not args.raw_figures and ann_png.is_file()) else raw_png
                if chosen.is_file():
                    rel = chosen.relative_to(work).as_posix()
                    ann = annotations.get(fig_id)
                    orig_info = orig_fig_caps.get(fig_id, {})
                    orig_num = orig_info.get("fig_num", "")
                    cap_raw = (cap_map.get(fig_id) or (ann.get("brief_zh", "") if ann else "")).strip().rstrip("。")
                    if cap_raw and re.match(r"^(?:图|Figure|Fig\.?)\s*[\dA-Z]", cap_raw):
                        cap_core = cap_raw
                    elif cap_raw and orig_num:
                        cap_core = f"图 {orig_num}：{cap_raw}"
                    elif orig_num:
                        cap_core = f"图 {orig_num}：{orig_info.get('cap_body_en', '')}".rstrip("：")
                    else:
                        cap_core = cap_raw or f"原书插图 {fig_id}"
                    cap_full = f"{cap_core}（原书第 {fig.get('orig_page', '?')} 页）"
                    anchor = f"fig-anchor-{fig_id}"
                    lof_entries.append((anchor, cap_full))
                    body_parts.append(
                        f'<div class="figure-block" id="{anchor}">'
                        f'<img src="{rel}" alt="{fig_id}" />'
                        f'<div class="figure-caption">{html.escape(cap_full)}</div>'
                        "</div>"
                    )
            i += 1
            continue

        m_head = re.match(r"^(#{1,4})\s+(.+)$", s)
        if m_head:
            raw_title = m_head.group(2).strip()
            level, formatted, add_to_toc = toc_oracle.classify(raw_title, cur_orig_page)
            clean_title = formatted.replace(r"\quad ", " ").replace(r"\enspace ", " ")
            anchor = f"sec-{len(toc_entries) + 1}"
            if add_to_toc:
                toc_entries.append((level, anchor, clean_title))
            if level == "chapter":
                cls = "chapter first-chapter" if first_chapter else "chapter"
                first_chapter = False
                body_parts.append(f'<h1 class="{cls}" id="{anchor}">{html.escape(clean_title)}</h1>')
            elif level == "section":
                body_parts.append(f'<h2 class="section" id="{anchor}">{html.escape(clean_title)}</h2>')
            elif level == "subsection":
                body_parts.append(f'<h3 class="subsection" id="{anchor}">{html.escape(clean_title)}</h3>')
            elif level == "subsubsection":
                body_parts.append(f'<h4 class="subsubsection">{html.escape(clean_title)}</h4>')
            else:
                body_parts.append(f'<div class="subhead">{html.escape(clean_title)}</div>')
            i += 1
            if raw_title.strip() in ("参考文献", "References", "参考资料") and references and not refs_emitted:
                j = i
                while j < n and (not lines[j].strip() or lines[j].strip().startswith("<!-- orig_page:")):
                    j += 1
                if j >= n or lines[j].strip().startswith("#") or lines[j].strip() == "[[REFERENCES]]":
                    body_parts.append(render_refs_html())
                    refs_emitted = True
                    if j < n and lines[j].strip() == "[[REFERENCES]]":
                        i = j + 1
            continue

        # Collect general Markdown block (paragraphs, lists, tables, blockquotes, fenced code)
        blk: list[str] = []
        if s.startswith("```"):
            blk.append(raw)
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                blk.append(lines[i])
                i += 1
            if i < n:
                blk.append(lines[i])
                i += 1
        elif "<table" in s.lower():
            blk.append(raw)
            while i < n and "</table>" not in lines[i].lower():
                i += 1
                if i < n:
                    blk.append(lines[i])
            i += 1
            body_parts.append(link_citations_html("\n".join(blk), references))
            continue
        else:
            while i < n:
                cs = lines[i].strip()
                if (
                    not cs
                    or cs.startswith("#")
                    or cs.startswith("$$")
                    or cs.startswith("```")
                    or cs.startswith("[[FIG:")
                    or cs in (":::en", "[[REFERENCES]]")
                    or cs.startswith("<!-- orig_page:")
                    or cs.startswith("<!-- eq:")
                    or "<table" in cs.lower()
                ):
                    break
                blk.append(lines[i])
                i += 1
        if blk:
            h_seg = md_inline_to_html("\n".join(blk))
            body_parts.append(link_citations_html(h_seg, references))

    if references and not refs_emitted:
        body_parts.append('<h1 class="chapter" id="sec-refs">参考文献</h1>')
        body_parts.append(render_refs_html())
        toc_entries.append(("chapter", "sec-refs", "参考文献"))

    if eq_bank is not None:
        eq_bank.save_and_close()
        if eq_bank.matched_count:
            print(f"[OK] 轻量化模式已生成 {eq_bank.matched_count} 张 300 DPI 原页无损公式图 -> {work / 'equations_png'}")

    toc_html = ""
    if toc_entries:
        lis = [f'<li class="toc-{lvl}"><a href="#{aid}">{html.escape(t)}</a></li>' for lvl, aid, t in toc_entries]
        toc_html = '<div class="toc-page"><div class="toc-title">目 录</div><ul class="toc-list">' + "\n".join(lis) + "</ul></div>"

    suffix = "bilingual" if args.bilingual else "zh"
    stem = f"{args.book}_{args.job}_{suffix}_light"
    html_path = work / f"{stem}.html"
    full_html = LIGHT_HTML_TEMPLATE.format(
        title=html.escape(zh_title),
        cover_html=cover_html,
        toc_html=toc_html,
        body_html="\n".join(body_parts),
    )
    html_path.write_text(full_html, encoding="utf-8")
    print(f"[OK] 轻量化排版 HTML 已生成 -> {html_path}")

    if args.html_only:
        return

    browser = _env_mod.check_browser()
    if not browser:
        raise RuntimeError("未检测到 Chrome / Edge / Chromium，无法导出轻量化 PDF（可先打开生成的 HTML 手动打印为 PDF）。")

    pdf_path = work / f"{stem}.pdf"
    cmd = [
        browser,
        "--headless",
        "--disable-gpu",
        "--no-sandbox",
        "--print-to-pdf-no-header",
        f"--print-to-pdf={pdf_path}",
        html_path.as_uri(),
    ]
    print(f"[RUN ] 正在使用 {Path(browser).name} 导出轻量化 PDF ...")
    subprocess.run(cmd, check=True)
    print(f"[OK] 轻量化 PDF 已生成 -> {pdf_path}")


if __name__ == "__main__":
    main()
