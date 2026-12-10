#!/usr/bin/env python3
"""Step 6 (TeX Edition): Convert pure-Chinese Markdown + annotated figures into a
publication-grade XeLaTeX (.tex) book and compile to PDF.

Features:
- Preserves original PDF cover page (lossless vector via pdfpages) + Chinese title banner
- Auto-generated clickable Chinese Table of Contents, List of Figures, and PDF bookmarks
- Original chapter/section/figure numbering preserved (even on partial page slices)
- True LaTeX floating figures ([htbp]) with natural aspect sizing & zero-overflow tables
- Parses both Markdown tables and MinerU HTML <table> blocks into booktabs longtables
- Keeps clean editable .tex source alongside final .pdf
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from common import job_dir, load_json, save_json
from equation_bank import EquationBankBuilder, discover_mineru_sources


# ---------------------------------------------------------------------------
# HTML <table> parser (for MinerU embedded HTML tables)
# ---------------------------------------------------------------------------
class SimpleTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._cur_row: list[str] | None = None
        self._cur_cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._cur_row = []
        elif t in ("td", "th"):
            self._cur_cell = []
        elif t == "br" and self._cur_cell is not None:
            self._cur_cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._cur_cell is not None and self._cur_row is not None:
            self._cur_row.append("".join(self._cur_cell).strip())
            self._cur_cell = None
        elif t == "tr" and self._cur_row is not None:
            if any(c.strip() for c in self._cur_row):
                self.rows.append(self._cur_row)
            self._cur_row = None

    def handle_data(self, data: str) -> None:
        if self._cur_cell is not None:
            self._cur_cell.append(data)


def parse_html_table(html_str: str) -> list[list[str]]:
    p = SimpleTableParser()
    p.feed(html_str)
    return p.rows


# ---------------------------------------------------------------------------
# LaTeX escaping, Unicode symbol mapping & inline Markdown converter
# ---------------------------------------------------------------------------
LATEX_ESCAPE_MAP = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
LATEX_ESCAPE_RE = re.compile(r"[\\&%$#_{}~^]")

# Unicode symbols often missing from Latin Modern Roman -> safe LaTeX equivalents
UNICODE_SYMBOL_MAP = {
    "⋄": r"$\diamond$",
    "◇": r"$\diamond$",
    "■": r"$\blacksquare$",
    "▶": r"$\blacktriangleright$",
    "★": r"$\bigstar$",
    "✓": r"$\checkmark$",
    "☑": r"$\boxtimes$",
    "≤": r"$\le$",
    "≥": r"$\ge$",
    "≠": r"$\ne$",
    "≡": r"$\equiv$",
    "±": r"$\pm$",
    "×": r"$\times$",
    "÷": r"$\div$",
    "≈": r"$\approx$",
    "∞": r"$\infty$",
    "∨": r"$\vee$",
    "∧": r"$\wedge$",
    "→": r"$\rightarrow$",
    "←": r"$\leftarrow$",
    "↔": r"$\leftrightarrow$",
    "−": "-",
    "°": r"$^\circ$",
    "²": r"$^2$",
    "³": r"$^3$",
    "¹": r"$^1$",
    "⁽": "(",
    "⁾": ")",
    "α": r"$\alpha$",
    "β": r"$\beta$",
    "γ": r"$\gamma$",
    "δ": r"$\delta$",
    "∆": r"$\Delta$",
    "Δ": r"$\Delta$",
    "ε": r"$\varepsilon$",
    "ζ": r"$\zeta$",
    "η": r"$\eta$",
    "θ": r"$\theta$",
    "ι": r"$\iota$",
    "κ": r"$\kappa$",
    "λ": r"$\lambda$",
    "μ": r"$\mu$",
    "ν": r"$\nu$",
    "ξ": r"$\xi$",
    "π": r"$\pi$",
    "ρ": r"$\rho$",
    "σ": r"$\sigma$",
    "ς": r"$\varsigma$",
    "τ": r"$\tau$",
    "υ": r"$\upsilon$",
    "φ": r"$\varphi$",
    "χ": r"$\chi$",
    "ψ": r"$\psi$",
    "ω": r"$\omega$",
    "Γ": r"$\Gamma$",
    "Θ": r"$\Theta$",
    "Λ": r"$\Lambda$",
    "Ξ": r"$\Xi$",
    "Π": r"$\Pi$",
    "Σ": r"$\Sigma$",
    "Φ": r"$\Phi$",
    "Ψ": r"$\Psi$",
    "Ω": r"$\Omega$",
}
UNICODE_SYMBOL_RE = re.compile("|".join(re.escape(k) for k in UNICODE_SYMBOL_MAP))
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

MATH_UNICODE_MAP = {
    "−": "-",
    "×": r"\times ",
    "÷": r"\div ",
    "±": r"\pm ",
    "≤": r"\le ",
    "≥": r"\ge ",
    "≠": r"\ne ",
    "≡": r"\equiv ",
    "≈": r"\approx ",
    "∞": r"\infty ",
    "∨": r"\vee ",
    "∧": r"\wedge ",
    "→": r"\to ",
    "°": r"^\circ",
    "α": r"\alpha ",
    "β": r"\beta ",
    "γ": r"\gamma ",
    "δ": r"\delta ",
    "∆": r"\Delta ",
    "Δ": r"\Delta ",
    "ε": r"\varepsilon ",
    "ζ": r"\zeta ",
    "η": r"\eta ",
    "θ": r"\theta ",
    "ι": r"\iota ",
    "κ": r"\kappa ",
    "λ": r"\lambda ",
    "μ": r"\mu ",
    "ν": r"\nu ",
    "ξ": r"\xi ",
    "π": r"\pi ",
    "ρ": r"\rho ",
    "σ": r"\sigma ",
    "ς": r"\varsigma ",
    "τ": r"\tau ",
    "υ": r"\upsilon ",
    "φ": r"\varphi ",
    "χ": r"\chi ",
    "ψ": r"\psi ",
    "ω": r"\omega ",
    "Γ": r"\Gamma ",
    "Θ": r"\Theta ",
    "Λ": r"\Lambda ",
    "Ξ": r"\Xi ",
    "Π": r"\Pi ",
    "Σ": r"\Sigma ",
    "Φ": r"\Phi ",
    "Ψ": r"\Psi ",
    "Ω": r"\Omega ",
}
MATH_UNICODE_RE = re.compile("|".join(re.escape(k) for k in MATH_UNICODE_MAP))
SPACED_OP_RE = re.compile(r"\\operatorname\*?\s*\{\s*([A-Za-z](?:\s+[A-Za-z]){1,8})\s*\}")
CJK_MATH_CMD_RE = re.compile(r"\\(?:mathrm|mathsf|mathbf)\s*\{([^{}]*[\u4e00-\u9fff][^{}]*)\}")
STD_MATH_OPS = {"min", "max", "sin", "cos", "tan", "cot", "log", "ln", "exp", "lim", "sup", "inf", "det", "arg"}


def escape_latex(text: str) -> str:
    clean = CONTROL_CHAR_RE.sub("", text)
    out = LATEX_ESCAPE_RE.sub(lambda m: LATEX_ESCAPE_MAP[m.group(0)], clean)
    out = UNICODE_SYMBOL_RE.sub(lambda m: UNICODE_SYMBOL_MAP[m.group(0)], out)
    return out


def escape_code_inline(code: str) -> str:
    # Escape special chars inside \texttt{...} and allow clean breaks on slashes
    clean = CONTROL_CHAR_RE.sub("", code)
    out = LATEX_ESCAPE_RE.sub(lambda m: LATEX_ESCAPE_MAP[m.group(0)], clean)
    out = UNICODE_SYMBOL_RE.sub(lambda m: UNICODE_SYMBOL_MAP[m.group(0)], out)
    out = out.replace("/", r"/\allowbreak{}")
    out = out.replace(r"\textbackslash{}", r"\textbackslash{}\allowbreak{}")
    return r"\codeinline{" + out + "}"


def sanitize_math(math_body: str) -> str:
    """Clean MinerU math quirks that break XeLaTeX or render CJK/symbols blank."""
    body = CONTROL_CHAR_RE.sub("", math_body).strip()
    body = MATH_UNICODE_RE.sub(lambda m: MATH_UNICODE_MAP[m.group(0)], body)
    # Fix CJK placed inside \mathrm{...} / \mathsf{...} / \mathbf{...} (invisible in math font!) -> \text{...}
    body = CJK_MATH_CMD_RE.sub(lambda m: r"\text{" + m.group(1) + "}", body)
    # Collapse MinerU's spaced \operatorname*{m i n} -> \min
    def fix_op(m: re.Match) -> str:
        word = re.sub(r"\s+", "", m.group(1))
        if word in STD_MATH_OPS:
            return "\\" + word + " "
        return rf"\operatorname{{{word}}}"
    body = SPACED_OP_RE.sub(fix_op, body)
    # Guard against orphan leading superscript/subscript like "^ { } 36"
    if body.startswith("^") or body.startswith("_"):
        body = "{}" + body
    return body


def looks_like_inline_math(inner: str) -> bool:
    """Distinguish real inline LaTeX math (including spaced '$ 40^\\circ $') from currency pairs."""
    s = inner.strip()
    if not s:
        return False
    # Real math in Chinese manuals never contains CJK characters (unless inside \text{...})
    if re.search(r"[\u4e00-\u9fff]", s) and r"\text" not in s and r"\mathrm" not in s:
        return False
    # If it contains any LaTeX command or math operator/sub/superscript, it's definitely math
    if re.search(r"[\\^_=<>+\-*/()\[\]{}|~]", s):
        return True
    # Single or short variable/symbol identifier (e.g., $x$, $H$, $k$, $T_p$, $N$)
    if re.fullmatch(r"[A-Za-z0-9.,'\s]{1,18}", s):
        return True
    return False


# ---------------------------------------------------------------------------
# Verbatim References loader & automatic clickable Author-Year citation linker
# ---------------------------------------------------------------------------
def load_references(work_dir: Path) -> list[dict[str, Any]]:
    """Load verbatim English references from parsed/references.json, or extract directly
    from MinerU raw content_list.json in work_dir or sibling part* dirs."""
    refs_json = work_dir / "parsed" / "references.json"
    if refs_json.is_file():
        data = load_json(refs_json)
        if isinstance(data, list) and data:
            return data

    refs: list[dict[str, Any]] = []
    for _job_meta, cl_path in discover_mineru_sources(work_dir):
        raw_items = load_json(cl_path)
        for it in raw_items:
            if it.get("type") == "list" and it.get("sub_type") == "ref_text":
                for r_txt in it.get("list_items") or []:
                    s = str(r_txt).strip()
                    if s:
                        refs.append({"ref_id": f"ref_{len(refs) + 1:03d}", "text": s})
    if refs:
        refs_json.parent.mkdir(parents=True, exist_ok=True)
        save_json(refs_json, refs)
    return refs


class CitationLinker:
    """Index verbatim reference entries and turn in-text citations into clickable \\hyperlink jumps."""

    def __init__(self, references: list[dict[str, Any]]) -> None:
        self.references = references
        # ref_id -> 1-based sequential bibliography number
        self.ref_num: dict[str, int] = {ref["ref_id"]: idx for idx, ref in enumerate(references, start=1)}
        # (author_key_lower, year_str) -> ref_id
        self.index: dict[tuple[str, str], str] = {}
        # (author_key_lower, base_4digit_year) -> list of ref_ids
        self.by_base_year: dict[tuple[str, str], list[str]] = {}
        self.linked_count = 0
        self._build_index()

    @staticmethod
    def _norm_author(s: str) -> str:
        s = s.lower().strip()
        s = re.sub(r"[^a-z0-9\s\-]", " ", s)
        return re.sub(r"\s+", " ", s).strip()

    def _register(self, key: str, year: str, ref_id: str) -> None:
        k = self._norm_author(key)
        if not k or len(k) < 2:
            return
        self.index.setdefault((k, year), ref_id)
        base_y = year[:4]
        self.by_base_year.setdefault((k, base_y), []).append(ref_id)

    def _build_index(self) -> None:
        for ref in self.references:
            ref_id = ref["ref_id"]
            txt = ref["text"]
            # Find publication year like ", 1999." or ", 2026a." in the first ~140 chars
            m_yr = re.search(r",\s*((?:19|20)\d{2}[a-z]?)(?=[.,\s])", txt[:180])
            if not m_yr:
                m_yr = re.search(r"\b((?:19|20)\d{2}[a-z]?)\b", txt[:180])
            if not m_yr:
                continue
            year = m_yr.group(1).lower()
            prefix = txt[: m_yr.start()].strip()
            if not prefix:
                continue

            # Primary key: text before the first comma (e.g., "Booij", "Deltares", "Delft3D IM", "SWAN UM", "de Waal")
            first_seg = prefix.split(",", 1)[0].strip()
            self._register(first_seg, year, ref_id)
            # Also register last word of first_seg for Dutch prefixes ("van der Westhuysen" -> "westhuysen")
            words = first_seg.split()
            if len(words) >= 2 and words[0].lower() in ("van", "de", "der", "den", "von", "le", "la"):
                self._register(words[-1], year, ref_id)
            # Register "Author1 and Author2" pairs if two authors
            m_two = re.match(r"^([^,]+),\s*[^,]+?\s+(?:and|&)\s+(?:[A-Z]\.\s*)+([A-Za-z\-]+)$", prefix)
            if m_two:
                a1, a2 = m_two.group(1).strip(), m_two.group(2).strip()
                self._register(f"{a1} and {a2}", year, ref_id)
                self._register(f"{a1} {a2}", year, ref_id)

    def lookup(self, author_raw: str, year_raw: str) -> str | None:
        yr = year_raw.strip().lower()
        # Strip 'et al.', 'etal.', '等', 'and ...'
        a = author_raw.strip()
        a_no_etal = re.sub(r"\s*(?:et\s*al\.?|等)\s*$", "", a, flags=re.I).strip()
        a_no_etal = a_no_etal.rstrip(",，.")
        # Try exact normalized author + year (handles "Delft3D IM", "SWAN UM", "Deltares", "Booij")
        for cand in (
            a_no_etal,
            re.split(r"\s+(?:and|&|与|和)\s+", a_no_etal, maxsplit=1)[0].strip(),
        ):
            k = self._norm_author(cand)
            if (k, yr) in self.index:
                return self.index[(k, yr)]
            # Fallback: last word of author (for "G.Ph. van Vledder" or "de Waal")
            w = k.split()
            if len(w) >= 2 and (w[-1], yr) in self.index:
                return self.index[(w[-1], yr)]
            # Fallback: if only 4-digit year cited and unique entry exists for that base year
            if len(yr) == 4 and (k, yr) in self.by_base_year and len(self.by_base_year[(k, yr)]) == 1:
                return self.by_base_year[(k, yr)][0]
        return None

    def _link_single_clause(self, clause: str) -> str:
        """Link a single citation clause like 'Booij et al., 1999' or 'Deltares, 2026d,b'."""
        # Match: Author [,， ] YYYY[a-z](, [a-z] | , YYYY[a-z])*
        m = re.match(
            r"^(\s*)([A-Za-z][A-Za-z0-9\s.\-&'，,与和等]{1,55}?)\s*[,，]\s*((?:19|20)\d{2}[a-z]?(?:\s*[,，]\s*(?:(?:19|20)\d{2}[a-z]?|[a-z]))*)(\s*)$",
            clause,
        )
        if not m:
            return escape_latex(clause)
        lead, author_part, years_part, trail = m.groups()
        # Split years_part into tokens like ['2026d', 'b'] or ['1999']
        year_tokens = [t.strip() for t in re.split(r"[,，]", years_part) if t.strip()]
        if not year_tokens:
            return escape_latex(clause)

        # Single year -> link as "[N] Author, Year" cleanly
        if len(year_tokens) == 1:
            rid = self.lookup(author_part, year_tokens[0])
            if rid:
                self.linked_count += 1
                num = self.ref_num[rid]
                inner = escape_latex(clause.strip())
                return f"{escape_latex(lead)}\\hyperlink{{{rid}}}{{[{num}] {inner}}}{escape_latex(trail)}"
            return escape_latex(clause)

        # Multiple years/suffixes (e.g., "Deltares, 2026d,b"): "[20] Deltares, 2026d, [18] b"
        cur_base_year = year_tokens[0][:4]
        out_parts: list[str] = []
        rid0 = self.lookup(author_part, year_tokens[0])
        if rid0:
            self.linked_count += 1
            num0 = self.ref_num[rid0]
            out_parts.append(f"\\hyperlink{{{rid0}}}{{[{num0}] {escape_latex(author_part)}, {escape_latex(year_tokens[0])}}}")
        else:
            out_parts.append(f"{escape_latex(author_part)}, {escape_latex(year_tokens[0])}")

        for tok in year_tokens[1:]:
            if re.fullmatch(r"[a-z]", tok.lower()):
                full_yr = cur_base_year + tok.lower()
            else:
                full_yr = tok.lower()
                cur_base_year = full_yr[:4]
            rid = self.lookup(author_part, full_yr)
            if rid:
                self.linked_count += 1
                num = self.ref_num[rid]
                out_parts.append(f"\\hyperlink{{{rid}}}{{[{num}] {escape_latex(tok)}}}")
            else:
                out_parts.append(escape_latex(tok))
        return escape_latex(lead) + ", ".join(out_parts) + escape_latex(trail)

    # Parenthetical citation group: （... 1999 ...） or (... 1999 ...)
    PAREN_CITE_RE = re.compile(r"([（(])([^（）()\n]{4,140}?(?:19|20)\d{2}[a-z]?[^（）()\n]{0,30}?)([）)])")
    # Narrative citation: "Booij et al. (1999)" or "Hasselmann 等（1973）" or "Whitham (1974)"
    NARRATIVE_CITE_RE = re.compile(
        r"\b([A-Z][A-Za-z\-]+(?:\s+(?:and|&|与|和)\s+[A-Z][A-Za-z\-]+|\s+(?:et\s*al\.?|等))?)\s*([（(])((?:19|20)\d{2}[a-z]?)([）)])"
    )

    def link_and_escape(self, text: str) -> str:
        """Escape plain text while converting recognizable citations to \\hyperlink{ref_XXX}{...}."""
        if not self.index:
            return escape_latex(text)

        # Pass 1: handle parenthetical citations first
        out: list[str] = []
        pos = 0
        for m in self.PAREN_CITE_RE.finditer(text):
            if m.start() > pos:
                out.append(self._link_narrative(text[pos : m.start()]))
            open_p, inner, close_p = m.groups()
            # Split multi-citations on ';' or '；'
            clauses = re.split(r"([;；])", inner)
            linked_clauses = []
            for ch in clauses:
                if ch in (";", "；"):
                    linked_clauses.append(escape_latex(ch))
                else:
                    linked_clauses.append(self._link_single_clause(ch))
            out.append(escape_latex(open_p) + "".join(linked_clauses) + escape_latex(close_p))
            pos = m.end()
        if pos < len(text):
            out.append(self._link_narrative(text[pos:]))
        return "".join(out)

    # Numeric bracket citations (common in IEEE/Nature/arXiv papers): [1], [2, 5], [3-5]
    NUM_CITE_RE = re.compile(r"\[(\d{1,3}(?:\s*[,–\-]\s*\d{1,3})*)\]")

    def _link_numeric(self, text: str) -> str:
        max_n = len(self.references)
        if max_n == 0:
            return escape_latex(text)
        out: list[str] = []
        pos = 0
        for m in self.NUM_CITE_RE.finditer(text):
            inner = m.group(1)
            # Validate all numbers fall within 1..len(references)
            nums = [int(x) for x in re.findall(r"\d+", inner)]
            if not nums or any(n < 1 or n > max_n for n in nums):
                continue
            if m.start() > pos:
                out.append(escape_latex(text[pos : m.start()]))
            # Link each number to ref_NNN
            tokens = re.split(r"(\d+)", inner)
            linked_toks = []
            for tok in tokens:
                if tok.isdigit():
                    n_val = int(tok)
                    rid = self.references[n_val - 1]["ref_id"]
                    self.linked_count += 1
                    linked_toks.append(f"\\hyperlink{{{rid}}}{{{tok}}}")
                else:
                    linked_toks.append(escape_latex(tok))
            out.append("[" + "".join(linked_toks) + "]")
            pos = m.end()
        if pos < len(text):
            out.append(escape_latex(text[pos:]))
        return "".join(out)

    def _link_narrative(self, text: str) -> str:
        out: list[str] = []
        pos = 0
        for m in self.NARRATIVE_CITE_RE.finditer(text):
            author_part, open_p, yr, close_p = m.groups()
            rid = self.lookup(author_part, yr)
            if not rid:
                continue
            if m.start() > pos:
                out.append(self._link_numeric(text[pos : m.start()]))
            self.linked_count += 1
            num = self.ref_num[rid]
            linked_txt = escape_latex(f"{author_part} {open_p}{yr}{close_p}")
            out.append(f"\\hyperlink{{{rid}}}{{[{num}] {linked_txt}}}")
            pos = m.end()
        if pos < len(text):
            out.append(self._link_numeric(text[pos:]))
        return "".join(out)


def render_references_latex(references: list[dict[str, Any]]) -> str:
    """Render sequentially numbered verbatim English references with hanging indent & \\hypertarget."""
    if not references:
        return ""
    lines = [
        r"\begin{reflist}",
    ]
    for idx, ref in enumerate(references, start=1):
        rid = ref["ref_id"]
        txt = escape_latex(ref["text"])
        lines.append(rf"\refitem{{{rid}}}{{{idx}}}{{{txt}}}")
    lines.append(r"\end{reflist}")
    return "\n".join(lines)


def plain_bookmark_text(raw: str) -> str:
    """Produce clean plain text for PDF outline bookmarks (avoids hyperref Unicode warnings)."""
    s = re.sub(r"`([^`\n]+)`", r"\1", raw)
    s = re.sub(r"\*\*([^*\n]+?)\*\*", r"\1", s)
    s = re.sub(r"\$([^$\n]+?)\$", r"\1", s)
    s = s.replace("\\", "")
    return escape_latex(s.strip())


# Match protected inline tokens in priority order:
# 1. inline code `...`
# 2. inline math $...$ (allows leading/trailing spaces like MinerU's '$ 40^\circ $', validated by looks_like_inline_math)
# 3. bold **...**
# 4. italic *...*
INLINE_TOKEN_RE = re.compile(
    r"(`[^`\n]+`)"
    r"|(\$(?:\\.|[^$\n])+?\$)"
    r"|(\*\*[^*\n]+?\*\*)"
    r"|(?<!\*)\*([^*\n]+?)\*(?!\*)"
)


def convert_inline(text: str, cite_linker: CitationLinker | None = None) -> str:
    """Convert inline Markdown (code, math, bold, italic, citations) to safe LaTeX."""
    def render_plain(seg: str) -> str:
        return cite_linker.link_and_escape(seg) if cite_linker else escape_latex(seg)

    parts: list[str] = []
    pos = 0
    for m in INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            parts.append(render_plain(text[pos : m.start()]))
        g_code, g_math, g_bold, g_ital = m.groups()
        if g_code is not None:
            raw_code = g_code[1:-1]
            # Unwrap math mistakenly wrapped in backticks like `$k-L$`
            if len(raw_code) >= 3 and raw_code.startswith("$") and raw_code.endswith("$") and looks_like_inline_math(raw_code[1:-1]):
                parts.append("$" + sanitize_math(raw_code[1:-1]) + "$")
            else:
                parts.append(escape_code_inline(raw_code))
        elif g_math is not None:
            inner_raw = g_math[1:-1]
            if looks_like_inline_math(inner_raw):
                parts.append("$" + sanitize_math(inner_raw) + "$")
            else:
                parts.append(render_plain(g_math))
        elif g_bold is not None:
            inner = convert_inline(g_bold[2:-2], cite_linker=cite_linker)
            parts.append(r"\textbf{" + inner + "}")
        elif g_ital is not None:
            inner = convert_inline(g_ital, cite_linker=cite_linker)
            parts.append(r"\emph{" + inner + "}")
        pos = m.end()
    if pos < len(text):
        parts.append(render_plain(text[pos:]))
    return "".join(parts)


def build_latex_table(rows: list[list[str]], cite_linker: CitationLinker | None = None) -> str:
    """Render a 2D table into a clean booktabs longtable with proportional column widths."""
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    norm_rows = [r + [""] * (ncols - len(r)) for r in rows]

    # Estimate visual weight of each column (strip LaTeX math commands for length)
    def vis_len(s: str) -> int:
        s2 = re.sub(r"\\[A-Za-z]+", "", s)
        return max(3, min(48, len(s2.strip())))

    col_weights: list[float] = []
    for c in range(ncols):
        lengths = [vis_len(r[c]) for r in norm_rows]
        # Blend max and average so one long cell gets adequate space without starving narrow numeric cols
        w = 0.65 * max(lengths) + 0.35 * (sum(lengths) / len(lengths))
        col_weights.append(max(4.0, w))

    total_w = sum(col_weights)
    # Available width ~ 0.94\linewidth minus tabcolsep overhead
    usable = max(0.75, 0.96 - 0.022 * ncols)
    col_specs: list[str] = []
    for w in col_weights:
        frac = max(0.055, usable * (w / total_w))
        col_specs.append(f">{{\\raggedright\\arraybackslash}}p{{{frac:.3f}\\linewidth}}")

    spec_str = "".join(col_specs)
    header = " & ".join(r"\textbf{" + convert_inline(c) + "}" for c in norm_rows[0]) + r" \\"
    body_lines = []
    for r in norm_rows[1:]:
        body_lines.append(" & ".join(convert_inline(c, cite_linker=cite_linker) for c in r) + r" \\")

    lines = [
        r"{\fontsize{10.5pt}{15pt}\selectfont",
        rf"\begin{{longtable}}{{{spec_str}}}",
        r"\toprule",
        header,
        r"\midrule",
        r"\endfirsthead",
        r"\toprule",
        header,
        r"\midrule",
        r"\endhead",
        r"\midrule",
        rf"\multicolumn{{{ncols}}}{{r}}{{\footnotesize\emph{{（接下页）}}}} \\",
        r"\endfoot",
        r"\bottomrule",
        r"\endlastfoot",
        *body_lines,
        r"\end{longtable}",
        r"}",
    ]
    return "\n".join(lines)


def load_original_figure_captions(
    work_dir: Path,
    manifest: dict[str, dict[str, Any]],
    source_pdf: Path | None,
) -> dict[str, dict[str, str]]:
    """Recover original figure numbers (e.g. '3.1', '9.12', 'A.2') and English captions from
    MinerU raw `image_caption`/`chart_caption` (plus PDF fallback below/above bbox)."""
    # Index MinerU image/chart items by orig_page
    mineru_imgs_by_page: dict[int, list[dict[str, Any]]] = {}
    for job_meta, cl_path in discover_mineru_sources(work_dir):
        l2o = {p["local_page"]: p["orig_page"] for p in job_meta.get("page_map", [])}
        ldims = {p["local_page"]: (p["width_pt"], p["height_pt"]) for p in job_meta.get("page_map", [])}
        raw_items = load_json(cl_path)
        for it in raw_items:
            if it.get("type") not in ("image", "chart"):
                continue
            local_p = int(it.get("page_idx", 0)) + 1
            orig_p = l2o.get(local_p)
            if not orig_p:
                continue
            cap_list = it.get("image_caption") or it.get("img_caption") or it.get("chart_caption") or []
            cap_en = " ".join(str(x).strip() for x in cap_list if str(x).strip()).strip()
            bbox = it.get("bbox")
            bbox_pt = None
            if isinstance(bbox, list) and len(bbox) == 4:
                w, h = ldims.get(local_p, (595.0, 842.0))
                if max(bbox) <= 1000.0 and any(v > 1.0 for v in bbox):
                    bbox_pt = [bbox[0] / 1000.0 * w, bbox[1] / 1000.0 * h, bbox[2] / 1000.0 * w, bbox[3] / 1000.0 * h]
                else:
                    bbox_pt = [float(v) for v in bbox]
            mineru_imgs_by_page.setdefault(orig_p, []).append({"bbox_pt": bbox_pt, "caption_en": cap_en})

    src_doc = pymupdf.open(source_pdf) if (source_pdf and source_pdf.is_file()) else None
    fig_num_re = re.compile(r"\b(?:Figure|Fig\.?)\s*([A-Z]?\d+(?:\.\d+)*|[A-Z]\.\d+(?:\.\d+)*)\s*[:.\-–]?\s*(.*)", re.I)

    recovered: dict[str, dict[str, str]] = {}
    for fig_id, fig in manifest.items():
        cap_en = (fig.get("caption_en") or "").strip()
        orig_p = fig.get("orig_page")
        bbox_pt = fig.get("bbox_pt")

        # 1. Match closest MinerU image/chart on the same orig_page if manifest caption_en is empty
        if not cap_en and isinstance(orig_p, int) and orig_p in mineru_imgs_by_page:
            cands = mineru_imgs_by_page[orig_p]
            if bbox_pt and len(bbox_pt) == 4:
                fcx = (bbox_pt[0] + bbox_pt[2]) / 2.0
                fcy = (bbox_pt[1] + bbox_pt[3]) / 2.0
                best_c = None
                best_d = 1e9
                for c in cands:
                    cb = c["bbox_pt"]
                    if not cb:
                        continue
                    ccx = (cb[0] + cb[2]) / 2.0
                    ccy = (cb[1] + cb[3]) / 2.0
                    dist = abs(fcx - ccx) + abs(fcy - ccy)
                    if dist < best_d:
                        best_d = dist
                        best_c = c
                if best_c and best_d < 120.0 and best_c["caption_en"]:
                    cap_en = best_c["caption_en"]
            elif len(cands) == 1 and cands[0]["caption_en"]:
                cap_en = cands[0]["caption_en"]

        # 2. Fallback: scan original PDF text right below/above bbox_pt for "Figure X.Y: ..."
        if not cap_en and src_doc is not None and isinstance(orig_p, int) and 1 <= orig_p <= len(src_doc) and bbox_pt:
            page = src_doc[orig_p - 1]
            pw, ph = page.rect.width, page.rect.height
            # Look in a band below bbox_pt (up to 70pt) first, then above (up to 50pt)
            bands = [
                pymupdf.Rect(max(0, bbox_pt[0] - 80), min(ph, bbox_pt[3] - 4), min(pw, bbox_pt[2] + 80), min(ph, bbox_pt[3] + 72)),
                pymupdf.Rect(max(0, bbox_pt[0] - 80), max(0, bbox_pt[1] - 52), min(pw, bbox_pt[2] + 80), max(0, bbox_pt[1] + 4)),
            ]
            for band in bands:
                txt = " ".join(page.get_text("text", clip=band).split())
                m_f = fig_num_re.search(txt)
                if m_f:
                    cap_en = f"Figure {m_f.group(1)}: {m_f.group(2).strip()}" if m_f.group(2).strip() else f"Figure {m_f.group(1)}"
                    break

        if cap_en:
            m_f = fig_num_re.search(cap_en)
            fig_num = m_f.group(1) if m_f else ""
            cap_body = m_f.group(2).strip() if m_f else cap_en
            recovered[fig_id] = {"fig_num": fig_num, "caption_en": cap_en, "cap_body_en": cap_body}

    if src_doc is not None:
        src_doc.close()
    return recovered


def build_figure_latex(
    fig_id: str,
    fig: dict[str, Any],
    ann: dict[str, Any] | None,
    cap_zh: str | None,
    work_dir: Path,
    prefer_annotated: bool = True,
    orig_fig_info: dict[str, str] | None = None,
) -> str:
    """Emit a true LaTeX floating figure using the annotated overlay image if available."""
    ann_png = work_dir / "figures_annotated" / f"{fig_id}.png"
    raw_png = work_dir / fig.get("png_path", f"figures/{fig_id}.png")
    chosen = ann_png if (prefer_annotated and ann_png.is_file()) else raw_png
    if not chosen.is_file():
        return f"% Missing figure image: {fig_id}"

    rel_path = chosen.relative_to(work_dir).as_posix()
    orig_page = fig.get("orig_page", "?")
    orig_num = (orig_fig_info or {}).get("fig_num", "").strip()
    orig_body_en = (orig_fig_info or {}).get("cap_body_en", "").strip()

    caption_raw = (cap_zh or "").strip() or (ann.get("brief_zh", "") if ann else "").strip()
    # Strip trailing period from brief_zh for cleaner caption formatting
    caption_raw = caption_raw.rstrip("。")

    has_num_prefix = bool(re.match(r"^(?:图|Figure|Fig\.?)\s*[\dA-Z]", caption_raw))
    if caption_raw and has_num_prefix:
        caption_core = caption_raw
    elif caption_raw and orig_num:
        caption_core = f"图 {orig_num}：{caption_raw}"
    elif orig_num and orig_body_en:
        caption_core = f"图 {orig_num}：{orig_body_en}"
    elif orig_num:
        caption_core = f"图 {orig_num}"
    elif caption_raw:
        caption_core = caption_raw
    else:
        caption_core = f"原书插图 {fig_id}"

    caption_full = f"{caption_core}（原书第 {orig_page} 页）"
    cap_tex = convert_inline(caption_full)

    # Smart natural width calculation (at 300 DPI) so GUI screenshots stay crisp & compact
    with Image.open(chosen) as im:
        px_w, px_h = im.size
    # If annotated image expanded canvas beyond raw image, scale smoothly against A4 textwidth (166mm)
    natural_mm = (px_w / 300.0) * 25.4
    textwidth_mm = 166.0
    # Slight boost (+24%) for readability, clamped to [0.76, 0.98] of \linewidth
    width_ratio = min(0.98, max(0.76, (natural_mm * 1.24) / textwidth_mm))
    # Very wide thin strip (like title bar fig_006) should use 0.92
    if px_w / max(1, px_h) > 4.5:
        width_ratio = min(0.95, max(0.80, width_ratio))
    # Portrait tall map/chart cap height to 0.66\textheight so caption + text always fit
    lines = [
        r"\begin{figure}[htbp]",
        r"  \centering",
        rf"  \includegraphics[width={width_ratio:.2f}\linewidth,height=0.66\textheight,keepaspectratio]{{{rel_path}}}",
        rf"  \caption*{{{cap_tex}}}",
        rf"  \addcontentsline{{lof}}{{figure}}{{{cap_tex}}}",
        r"\end{figure}",
    ]
    return "\n".join(lines)


class PdfTocOracle:
    """Ground-truth heading level oracle backed by the original PDF's native bookmark outline (doc.get_toc()).
    Prevents numbered in-text lists (like '1 Uniform profile', '2 Linear profile', '3 Step profile'
    inside Section 9.11) and unnumbered sublabels ('Remark:', 'Example:') from being promoted to
    fake chapters or polluting the Table of Contents."""

    def __init__(self, source_pdf: Path | None) -> None:
        self.has_toc = False
        # code (e.g. "9", "9.11", "A", "A.2.1") -> list of (level, page_no, title)
        self.by_code: dict[str, list[tuple[int, int, str]]] = {}
        # page_no -> list of (level, title) for unnumbered TOC entries
        self.unnumbered_by_page: dict[int, list[tuple[int, str]]] = {}
        self._consumed_unnumbered: set[tuple[int, int]] = set()
        self._last_chapter_num: int = 0
        if source_pdf and source_pdf.is_file():
            self._load(source_pdf)

    def _load(self, source_pdf: Path) -> None:
        with pymupdf.open(source_pdf) as doc:
            toc = doc.get_toc()
        if not toc:
            return
        self.has_toc = True
        for lvl, title, page in toc:
            t = str(title).strip()
            if not t or t.lower().startswith(("list of ", "contents", "table of contents")):
                continue
            m_num = re.match(r"^(\d+(?:\.\d+)*)\s+", t)
            m_app = re.match(r"^([A-Z](?:\.\d+)*)\s+", t)
            if m_num:
                self.by_code.setdefault(m_num.group(1), []).append((int(lvl), int(page), t))
            elif m_app:
                self.by_code.setdefault(m_app.group(1), []).append((int(lvl), int(page), t))
            else:
                self.unnumbered_by_page.setdefault(int(page), []).append((int(lvl), t))

    def _match_code(self, code: str, cur_page: int | None, expected_lvl: int | None = None) -> tuple[int, int] | None:
        cands = self.by_code.get(code)
        if not cands:
            return None
        if expected_lvl is not None:
            cands = [c for c in cands if c[0] == expected_lvl]
            if not cands:
                return None
        if cur_page is None:
            return cands[0][0], cands[0][1]
        best = min(cands, key=lambda c: abs(c[1] - cur_page))
        # Single-number/letter chapter codes require tight page proximity (+-4 pages) so in-text lists
        # like '1 Uniform profile' on p.221 never match Chapter 1 on p.23!
        if "." not in code and abs(best[1] - cur_page) > 4:
            return None
        return best[0], best[1]

    @staticmethod
    def _lvl_to_name(lvl: int) -> str:
        if lvl <= 1:
            return "chapter"
        if lvl == 2:
            return "section"
        if lvl == 3:
            return "subsection"
        return "subsubsection"

    def classify(self, title: str, cur_page: int | None) -> tuple[str, str, bool]:
        """Return (level_name, formatted_title, add_to_toc).
        level_name is one of: 'chapter', 'section', 'subsection', 'subsubsection', 'subhead'."""
        t = title.strip()
        if t in ("参考文献", "References", "参考资料"):
            return "chapter", "参考文献", True

        # Normalize explicit Chinese chapter / appendix prefixes
        m_zh_ch = re.match(r"^第\s*(\d+)\s*章\s*(.+)$", t)
        m_zh_app = re.match(r"^附录\s*([A-Z])\s*(?:[:：]\s*)?(.+)$", t)
        m_num = re.match(r"^(\d+(?:\.\d+)*)\s+(.+)$", t)
        m_app = re.match(r"^([A-Z](?:\.\d+)*)\s+(.+)$", t)

        code: str | None = None
        rest: str = t
        is_appendix = False

        if m_zh_ch:
            code, rest = m_zh_ch.group(1), m_zh_ch.group(2).strip()
        elif m_zh_app:
            code, rest, is_appendix = m_zh_app.group(1), m_zh_app.group(2).strip(), True
        elif m_num:
            code, rest = m_num.group(1), m_num.group(2).strip()
        elif m_app:
            code, rest, is_appendix = m_app.group(1), m_app.group(2).strip(), True

        if code is not None:
            depth = code.count(".")
            # Single-level chapter / appendix candidate (e.g. "9 ...", "A ...", or fake list "1 Uniform profile")
            if depth == 0:
                if self.has_toc:
                    hit = self._match_code(code, cur_page, expected_lvl=1)
                    if hit is not None:
                        if code.isdigit():
                            self._last_chapter_num = max(self._last_chapter_num, int(code))
                            return "chapter", f"第 {code} 章\\quad {rest}", True
                        return "chapter", f"附录 {code}\\quad {rest}", True
                    # Not a real chapter in PDF TOC -> render as clean in-text numbered subheading (NO page break, NO TOC)
                    return "subhead", f"{code}.\\enspace {rest}", False
                # Fallback without PDF TOC: enforce strictly increasing chapter numbers
                if code.isdigit():
                    num_val = int(code)
                    if num_val == self._last_chapter_num + 1 or (self._last_chapter_num == 0 and num_val <= 15):
                        self._last_chapter_num = num_val
                        return "chapter", f"第 {code} 章\\quad {rest}", True
                    return "subhead", f"{code}.\\enspace {rest}", False
                return "chapter", f"附录 {code}\\quad {rest}", True

            # Dotted section/subsection/subsubsection (e.g. "9.11 ...", "A.2.1 ...", "6.4.2.4 ...")
            if self.has_toc:
                hit = self._match_code(code, cur_page)
                if hit is not None:
                    lvl = hit[0]
                    return self._lvl_to_name(lvl), f"{code}\\quad {rest}", (lvl <= 3)
            # Infer cleanly by dot depth
            lvl = depth + 1
            return self._lvl_to_name(lvl), f"{code}\\quad {rest}", (lvl <= 3)

        # Unnumbered heading (e.g. "说明：", "示例", "Edit spectral space", "敏感性分析")
        if self.has_toc and cur_page is not None:
            for dp in (0, -1, 1):
                p = cur_page + dp
                entries = self.unnumbered_by_page.get(p)
                if not entries:
                    continue
                for idx_e, (lvl, _orig_t) in enumerate(entries):
                    if _orig_t.lower() == "references":
                        continue
                    key = (p, idx_e)
                    if key not in self._consumed_unnumbered:
                        self._consumed_unnumbered.add(key)
                        return self._lvl_to_name(lvl), t, (lvl <= 3)
            # Not in PDF TOC -> clean bold in-text subheading without polluting TOC or headers
            return "subhead", t, False

        return "subhead", t, False


def markdown_to_latex_body(
    md_text: str,
    manifest: dict[str, dict[str, Any]],
    annotations: dict[str, dict[str, Any]],
    work_dir: Path,
    prefer_annotated: bool = True,
    references: list[dict[str, Any]] | None = None,
    cite_linker: CitationLinker | None = None,
    eq_bank: EquationBankBuilder | None = None,
    toc_oracle: PdfTocOracle | None = None,
    orig_fig_caps: dict[str, dict[str, str]] | None = None,
    bilingual: bool = False,
) -> tuple[str, list[dict[str, str]]]:
    """Convert translated Markdown (with [[FIG:...]], [[CAP:...]], [[REFERENCES]], math, tables) to XeLaTeX body."""
    issues: list[dict[str, str]] = []
    references = references or []
    refs_emitted = False
    oracle = toc_oracle or PdfTocOracle(None)
    orig_fig_caps = orig_fig_caps or {}

    def strip_issue(m: re.Match) -> str:
        issues.append({"source": "draft", "detail": m.group(1).strip()})
        return ""

    text = re.sub(r"(?m)^\[\[ISSUE:\s*(.+?)\]\]\s*$", strip_issue, md_text)

    # Extract [[CAP:fig_xxx]] lines
    cap_map: dict[str, str] = {}

    def strip_cap(m: re.Match) -> str:
        cap_map[m.group(1)] = m.group(2).strip()
        return ""

    text = re.sub(r"(?m)^\[\[CAP:(fig_\d+)\]\]\s*(.+)$", strip_cap, text)
    # Preserve page & equation ID comments as LaTeX comments for tracking
    text = re.sub(r"<!--\s*orig_page:(\d+)\s*-->", r"% --- orig_page:\1 ---", text)
    text = re.sub(r"<!--\s*eq:(eq_\d+)\s*-->", r"% --- eq:\1 ---", text)

    lines = text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    has_seen_chapter = False
    cur_orig_page: int | None = None
    pending_eq_id: str | None = None

    while i < n:
        raw = lines[i]
        stripped = raw.strip()

        if not stripped:
            i += 1
            continue

        if stripped.startswith("% --- orig_page:"):
            m_op = re.search(r"orig_page:(\d+)", stripped)
            if m_op:
                cur_orig_page = int(m_op.group(1))
            out.append(stripped)
            i += 1
            continue

        if stripped.startswith("% --- eq:"):
            m_eq = re.search(r"eq:(eq_\d+)", stripped)
            pending_eq_id = m_eq.group(1) if m_eq else None
            i += 1
            continue

        # 0. Verbatim References placeholder [[REFERENCES]]
        if stripped == "[[REFERENCES]]":
            if references and not refs_emitted:
                out.append(render_references_latex(references))
                refs_emitted = True
            i += 1
            continue

        # 0b. Bilingual English block :::en ... :::
        if stripped == ":::en":
            en_lines: list[str] = []
            i += 1
            while i < n and lines[i].strip() != ":::":
                en_lines.append(lines[i])
                i += 1
            i += 1  # skip closing :::
            if bilingual and en_lines:
                en_body_parts: list[str] = []
                k = 0
                while k < len(en_lines):
                    es = en_lines[k].strip()
                    if not es:
                        k += 1
                        continue
                    if es.startswith("$$"):
                        eb: list[str] = []
                        if es != "$$" and es.endswith("$$") and len(es) > 4:
                            mb = es[2:-2].strip()
                            k += 1
                        else:
                            if len(es) > 2:
                                eb.append(es[2:])
                            k += 1
                            while k < len(en_lines) and not en_lines[k].strip().endswith("$$"):
                                eb.append(en_lines[k])
                                k += 1
                            if k < len(en_lines):
                                if len(en_lines[k].strip()) > 2:
                                    eb.append(en_lines[k].strip()[:-2])
                                k += 1
                            mb = "\n".join(l for l in eb if l.strip()).strip()
                        v_info = eq_bank.try_embed_equation(cur_orig_page, mb) if eq_bank else None
                        if v_info is not None:
                            macro = r"\eqclipnarrow" if v_info.get("is_narrow") else r"\eqclip"
                            en_body_parts.append(rf"{macro}{{{v_info['page']}}}")
                        else:
                            en_body_parts.append("\n".join([r"\begin{equation*}", sanitize_math(mb), r"\end{equation*}"]))
                    else:
                        p_buf: list[str] = []
                        while k < len(en_lines) and en_lines[k].strip() and not en_lines[k].strip().startswith("$$"):
                            p_buf.append(convert_inline(en_lines[k].strip(), cite_linker=cite_linker))
                            k += 1
                        if p_buf:
                            en_body_parts.append("\n".join(p_buf))
                if en_body_parts:
                    out.append("\n".join([r"\begin{enblock}", "\n\n".join(en_body_parts), r"\end{enblock}"]))
            continue

        # 1. Fenced code block ``` ... ```
        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # skip closing ```
            out.append("\n".join([r"\begin{codebox}", *code_lines, r"\end{codebox}"]))
            continue

        # 2. Display math $$ ... $$
        if stripped.startswith("$$"):
            math_lines: list[str] = []
            if stripped != "$$" and stripped.endswith("$$") and len(stripped) > 4:
                math_body = stripped[2:-2].strip()
                i += 1
            else:
                if len(stripped) > 2:
                    math_lines.append(stripped[2:])
                i += 1
                while i < n:
                    cur = lines[i].strip()
                    if cur.endswith("$$"):
                        if len(cur) > 2:
                            math_lines.append(cur[:-2])
                        i += 1
                        break
                    math_lines.append(lines[i])
                    i += 1
                math_body = "\n".join(l for l in math_lines if l.strip()).strip()
            eq_hint = pending_eq_id
            pending_eq_id = None
            vec_info = eq_bank.try_embed_equation(cur_orig_page, math_body, eq_id_hint=eq_hint) if eq_bank else None
            if vec_info is not None:
                macro = r"\eqclipnarrow" if vec_info.get("is_narrow") else r"\eqclip"
                out.append(rf"{macro}{{{vec_info['page']}}}")
            else:
                out.append("\n".join([r"\begin{equation*}", sanitize_math(math_body), r"\end{equation*}"]))
            continue

        # 3. Figure anchor [[FIG:fig_xxx]]
        m_fig = re.fullmatch(r"\[\[FIG:(fig_\d+)\]\]", stripped)
        if m_fig:
            fig_id = m_fig.group(1)
            fig = manifest.get(fig_id)
            if fig:
                out.append(
                    build_figure_latex(
                        fig_id,
                        fig,
                        annotations.get(fig_id),
                        cap_map.get(fig_id),
                        work_dir,
                        prefer_annotated=prefer_annotated,
                        orig_fig_info=orig_fig_caps.get(fig_id),
                    )
                )
            i += 1
            continue

        # 4. Embedded HTML <table>...</table>
        if "<table" in stripped.lower():
            tbl_buf = [raw]
            while i < n and "</table>" not in lines[i].lower():
                i += 1
                if i < n:
                    tbl_buf.append(lines[i])
            i += 1
            rows = parse_html_table("\n".join(tbl_buf))
            if rows:
                out.append(build_latex_table(rows, cite_linker=cite_linker))
            continue

        # 5. Markdown pipe table
        if stripped.startswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
            md_rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                row_str = lines[i].strip().strip("|")
                cells = [c.strip() for c in row_str.split("|")]
                md_rows.append(cells)
                i += 1
            # drop separator row (index 1)
            if len(md_rows) >= 2:
                clean_rows = [md_rows[0]] + md_rows[2:]
                out.append(build_latex_table(clean_rows, cite_linker=cite_linker))
            continue

        # 6. Headings (# .. ####)
        m_head = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m_head:
            raw_title = m_head.group(2).strip()
            level, formatted, add_to_toc = oracle.classify(raw_title, cur_orig_page)
            # Convert inline math/code inside heading text, preserving \quad / \enspace
            if r"\quad " in formatted:
                prefix, rest = formatted.split(r"\quad ", 1)
                tex_title = f"{escape_latex(prefix)}\\quad {convert_inline(rest)}"
                toc_visual = f"{escape_latex(prefix)}\\enspace {convert_inline(rest)}"
                toc_plain = f"{escape_latex(prefix)} {plain_bookmark_text(rest)}"
            elif r"\enspace " in formatted:
                prefix, rest = formatted.split(r"\enspace ", 1)
                tex_title = f"{escape_latex(prefix)}\\enspace {convert_inline(rest)}"
                toc_visual = tex_title
                toc_plain = f"{escape_latex(prefix)} {plain_bookmark_text(rest)}"
            else:
                tex_title = convert_inline(formatted)
                toc_visual = tex_title
                toc_plain = plain_bookmark_text(formatted)

            toc_entry = rf"\texorpdfstring{{{toc_visual}}}{{{toc_plain}}}"
            is_ref_heading = raw_title.strip() in ("参考文献", "References", "参考资料")

            if level == "chapter":
                if has_seen_chapter:
                    out.append(r"\FloatBarrier")
                has_seen_chapter = True
                out.append(rf"\chapter*{{{tex_title}}}")
                if add_to_toc:
                    out.append(rf"\addcontentsline{{toc}}{{chapter}}{{{toc_entry}}}")
                out.append(rf"\markboth{{{toc_visual}}}{{{toc_visual}}}")
            elif level == "section":
                out.append(rf"\section*{{{tex_title}}}")
                if add_to_toc:
                    out.append(rf"\addcontentsline{{toc}}{{section}}{{{toc_entry}}}")
                out.append(rf"\markright{{{toc_visual}}}")
            elif level == "subsection":
                out.append(rf"\subsection*{{{tex_title}}}")
                if add_to_toc:
                    out.append(rf"\addcontentsline{{toc}}{{subsection}}{{{toc_entry}}}")
            elif level == "subsubsection":
                out.append(rf"\subsubsection*{{{tex_title}}}")
            else:
                # Non-TOC bold in-text subheading (numbered list item like '1. 均匀剖面' or label like '说明：')
                out.append(rf"\subhead{{{tex_title}}}")
            i += 1

            # If this is a References heading followed immediately by another heading / EOF / [[REFERENCES]],
            # inject verbatim English references with clickable \hypertarget anchors automatically
            if is_ref_heading and references and not refs_emitted:
                j = i
                while j < n and (not lines[j].strip() or lines[j].strip().startswith("% --- orig_page:")):
                    j += 1
                if j >= n or lines[j].strip().startswith("#") or lines[j].strip() == "[[REFERENCES]]":
                    out.append(render_references_latex(references))
                    refs_emitted = True
                    if j < n and lines[j].strip() == "[[REFERENCES]]":
                        i = j + 1
            continue

        # 7. Blockquote (> ...), merging consecutive quote lines even across single blank lines
        if stripped.startswith(">"):
            bq_lines: list[str] = []
            while i < n:
                cur_s = lines[i].strip()
                if cur_s.startswith(">"):
                    bq_lines.append(re.sub(r"^>\s?", "", cur_s))
                    i += 1
                elif not cur_s and i + 1 < n and lines[i + 1].strip().startswith(">"):
                    i += 1
                else:
                    break
            bq_tex = "\n\n".join(convert_inline(l, cite_linker=cite_linker) for l in bq_lines if l)
            out.append("\n".join([r"\begin{notebox}", bq_tex, r"\end{notebox}"]))
            continue

        # 8. Unordered or ordered lists (supports 1 level of nesting)
        if re.match(r"^(\s*)([-*]|\d+\.)\s+", raw):
            list_tex, i = parse_list_block(lines, i, cite_linker=cite_linker)
            out.append(list_tex)
            continue

        # 9. Normal paragraph (collect consecutive plain lines)
        para_lines: list[str] = []
        while i < n:
            s = lines[i].strip()
            if (
                not s
                or s.startswith("#")
                or s.startswith(">")
                or s.startswith("```")
                or s.startswith("$$")
                or s.startswith("[[FIG:")
                or s == "[[REFERENCES]]"
                or s == ":::en"
                or s.startswith("% --- orig_page:")
                or "<table" in s.lower()
                or (s.startswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()))
                or re.match(r"^(\s*)([-*]|\d+\.)\s+", lines[i])
            ):
                break
            para_lines.append(lines[i])
            i += 1

        # Respect explicit Markdown hard line breaks (trailing two spaces)
        rendered_para: list[str] = []
        for idx_p, pl in enumerate(para_lines):
            hard_br = pl.endswith("  ") and idx_p < len(para_lines) - 1
            rendered_para.append(convert_inline(pl.strip(), cite_linker=cite_linker) + (r" \\" if hard_br else ""))
        para_tex = "\n".join(rendered_para)
        # Keep bold table captions (e.g., **表 3：...**) glued to the following table
        if re.match(r"^\*\*表\s*[\dA-Za-z.\-]", para_lines[0].strip()):
            para_tex = r"\Needspace{6\baselineskip}" + "\n" + para_tex + r"\nopagebreak"
        out.append(para_tex + "\n")

    # Safety net: if references were extracted from MinerU but never placed, append them cleanly at the end
    if references and not refs_emitted:
        out.append(r"\FloatBarrier")
        out.append(r"\chapter*{参考文献}")
        out.append(r"\addcontentsline{toc}{chapter}{参考文献}")
        out.append(r"\markboth{参考文献}{参考文献}")
        out.append(render_references_latex(references))

    return "\n\n".join(out), issues


def parse_list_block(
    lines: list[str],
    start: int,
    cite_linker: CitationLinker | None = None,
) -> tuple[str, int]:
    """Parse Markdown bullet/numbered list with optional nested sub-list."""
    first_m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", lines[start])
    assert first_m is not None
    base_indent = len(first_m.group(1))
    is_ordered = first_m.group(2)[0].isdigit()
    env = "enumerate" if is_ordered else "itemize"

    out = [rf"\begin{{{env}}}"]
    i = start
    n = len(lines)
    while i < n:
        raw = lines[i]
        if not raw.strip():
            # Peek if list continues after blank line
            if i + 1 < n and re.match(r"^(\s*)([-*]|\d+\.)\s+", lines[i + 1]):
                next_indent = len(re.match(r"^(\s*)", lines[i + 1]).group(1))
                if next_indent >= base_indent:
                    i += 1
                    continue
            break
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", raw)
        if not m:
            break
        indent = len(m.group(1))
        cur_ordered = m.group(2)[0].isdigit()
        if indent > base_indent:
            sub_tex, i = parse_list_block(lines, i, cite_linker=cite_linker)
            out.append(sub_tex)
            continue
        if indent < base_indent or cur_ordered != is_ordered:
            break
        out.append(r"  \item " + convert_inline(m.group(3).strip(), cite_linker=cite_linker))
        i += 1
    out.append(rf"\end{{{env}}}")
    return "\n".join(out), i


# ---------------------------------------------------------------------------
# XeLaTeX Book Template
# ---------------------------------------------------------------------------
TEX_TEMPLATE = r"""% !TEX program = xelatex
\documentclass[a4paper,zihao=-4,oneside,openany]{ctexbook}

\usepackage[top=21mm,bottom=21mm,left=19mm,right=19mm,headheight=20pt]{geometry}
\usepackage{graphicx}
\usepackage{pdfpages}
\usepackage{amsmath,amssymb,amsfonts}
\usepackage{booktabs}
\usepackage{longtable}
\usepackage{array}
\usepackage{xcolor}
\usepackage{enumitem}
\usepackage{caption}
\usepackage{placeins}
\usepackage{needspace}
\usepackage{fancyhdr}
\usepackage{tikz}
\usepackage[most]{tcolorbox}
\usepackage{fvextra}
\usepackage[
  colorlinks=true,
  linkcolor=navblue,
  urlcolor=navblue,
  bookmarks=true,
  bookmarksnumbered=true,
  bookmarksopen=true,
  pdftitle={__PDF_TITLE__}
]{hyperref}

% Color palette (Deltares-inspired clean engineering blue)
\definecolor{navblue}{HTML}{1D4ED8}
\definecolor{headingdark}{HTML}{0F172A}
\definecolor{mutedgray}{HTML}{475569}
\definecolor{codebg}{HTML}{F1F5F9}
\definecolor{codefg}{HTML}{0F172A}
\definecolor{notebg}{HTML}{EFF6FF}
\definecolor{noteborder}{HTML}{2563EB}

% Typography & spacing (comfortable 12pt / 小四 body text)
\linespread{1.30}
\setlength{\parskip}{0.45em}
\setlength{\parindent}{0pt}
\setlength{\textfloatsep}{12pt plus 3pt minus 3pt}
\setlength{\floatsep}{10pt plus 2pt minus 2pt}
\setlength{\intextsep}{10pt plus 2pt minus 2pt}
\renewcommand{\topfraction}{0.88}
\renewcommand{\bottomfraction}{0.80}
\renewcommand{\textfraction}{0.10}
\renewcommand{\floatpagefraction}{0.75}

% Headings style
\ctexset{
  chapter = {
    format = \LARGE\bfseries\sffamily\color{headingdark},
    beforeskip = 10pt,
    afterskip = 12pt,
  },
  section = {
    format = \Large\bfseries\sffamily\color{headingdark},
    beforeskip = 12pt,
    afterskip = 6pt,
  },
  subsection = {
    format = \large\bfseries\sffamily\color{headingdark},
    beforeskip = 9pt,
    afterskip = 4pt,
  },
  subsubsection = {
    format = \normalsize\bfseries\color{mutedgray},
    beforeskip = 7pt,
    afterskip = 3pt,
  },
}

% List spacing
\setlist{itemsep=2.5pt, parsep=0pt, topsep=4pt, leftmargin=1.8em}

% Caption style
\captionsetup{
  font={normalsize,sf},
  labelfont=bf,
  justification=centering,
  skip=5pt,
  textfont={color=mutedgray}
}

% Inline code styling
\newcommand{\codeinline}[1]{{\ttfamily\color{codefg}#1}}

% In-text non-TOC bold subheading (for numbered list items & unnumbered sub-labels)
\newcommand{\subhead}[1]{\par\addvspace{8pt}\noindent{\sffamily\bfseries\color{headingdark}#1}\par\nopagebreak\addvspace{3pt}}

% Lossless original vector equation clip (single-column & narrow double-column variants)
\newcommand{\eqclip}[1]{\par\vspace{4pt}\noindent\makebox[\linewidth][c]{\includegraphics[page=#1,width=0.98\linewidth,height=0.48\textheight,keepaspectratio]{equations.pdf}}\par\vspace{4pt}}
\newcommand{\eqclipnarrow}[1]{\par\vspace{4pt}\noindent\makebox[\linewidth][c]{\includegraphics[page=#1,width=0.62\linewidth,height=0.42\textheight,keepaspectratio]{equations.pdf}}\par\vspace{4pt}}

% Bilingual mode: English paragraph placed cleanly above Chinese translation
\newtcolorbox{enblock}{
  enhanced,
  breakable,
  colback=white,
  colframe=codebg,
  boxrule=0pt,
  leftrule=2pt,
  arc=0pt,
  left=8pt,
  right=2pt,
  top=2pt,
  bottom=2pt,
  before skip=6pt,
  after skip=3pt,
  fontupper=\fontsize{10.5pt}{15pt}\selectfont\color{mutedgray}
}

% Verbatim numbered References list with aligned hanging indent & top-aligned jump targets
\newenvironment{reflist}{%
  \begingroup
  \fontsize{10.5pt}{15pt}\selectfont
  \setlength{\parindent}{-2.6em}%
  \setlength{\leftskip}{2.6em}%
  \setlength{\parskip}{0.45em}%
  \raggedright
}{\par\endgroup}
\newcommand{\refitem}[3]{\par\noindent\hspace*{-2.6em}\raisebox{\baselineskip}[0pt][0pt]{\hypertarget{#1}{}}\makebox[2.6em][l]{\textbf{\color{navblue}[#2]}}#3\par}

% Blockquote note box
\newtcolorbox{notebox}{
  enhanced,
  breakable,
  colback=notebg,
  colframe=noteborder,
  boxrule=0pt,
  leftrule=3pt,
  arc=2pt,
  left=9pt,
  right=9pt,
  top=7pt,
  bottom=7pt,
  fontupper=\fontsize{11pt}{16.5pt}\selectfont
}

% Fenced code block box
\newtcblisting{codebox}{
  listing only,
  breakable,
  colback=codebg,
  colframe=codebg,
  arc=3pt,
  left=8pt,
  right=8pt,
  top=6pt,
  bottom=6pt,
  listing options={
    basicstyle=\ttfamily\small\color{codefg},
    breaklines=true,
    columns=flexible
  }
}

% Headers & footers
\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\footnotesize\sffamily\color{mutedgray}__HEADER_TITLE__}
\fancyhead[R]{\footnotesize\sffamily\color{mutedgray}\leftmark}
\fancyfoot[C]{\footnotesize\sffamily\color{mutedgray}第 \thepage\ 页}
\renewcommand{\headrulewidth}{0.4pt}
\renewcommand{\headrule}{\hbox to\headwidth{\color{codebg}\leaders\hrule height \headrulewidth\hfill}}
\fancypagestyle{plain}{
  \fancyhf{}
  \fancyfoot[C]{\footnotesize\sffamily\color{mutedgray}第 \thepage\ 页}
  \renewcommand{\headrulewidth}{0pt}
}

\renewcommand{\contentsname}{目\quad 录}
\renewcommand{\listfigurename}{插图目录}

\begin{document}

__COVER_BLOCK__

\frontmatter
\tableofcontents
\clearpage
\listoffigures
\clearpage

\mainmatter
__BODY__

\end{document}
"""


def extract_cover_pdf(source_pdf: Path, out_cover: Path) -> bool:
    """Extract page 1 of source PDF losslessly for pdfpages embedding."""
    if not source_pdf.is_file():
        return False
    with pymupdf.open(source_pdf) as src:
        if len(src) < 1:
            return False
        cover = pymupdf.open()
        cover.insert_pdf(src, from_page=0, to_page=0)
        cover.save(out_cover)
        cover.close()
    return True


def make_cover_block(has_cover: bool, zh_title: str, subtitle: str) -> str:
    if has_cover:
        # Embed original cover page losslessly and overlay a clean Chinese edition banner at bottom
        banner = (
            r"\begin{tikzpicture}[remember picture,overlay]"
            r"\fill[navblue] (current page.south west) rectangle ([yshift=23mm]current page.south east);"
            rf"\node[anchor=west,text=white,font=\sffamily\bfseries\Large] at ([xshift=16mm,yshift=13.5mm]current page.south west) {{{escape_latex(zh_title)}}};"
            rf"\node[anchor=west,text=white!88,font=\sffamily\small] at ([xshift=16mm,yshift=6mm]current page.south west) {{{escape_latex(subtitle)}}};"
            r"\end{tikzpicture}"
        )
        return (
            r"\includepdf[pages=1,pagecommand={"
            + r"\thispagestyle{empty}"
            + banner
            + r"}]{cover.pdf}"
        )
    return (
        r"\begin{titlepage}\centering\vspace*{4cm}"
        rf"{{\Huge\bfseries\sffamily\color{{headingdark}} {escape_latex(zh_title)} \par}}"
        r"\vspace{1.2cm}"
        rf"{{\large\color{{mutedgray}} {escape_latex(subtitle)} \par}}"
        r"\end{titlepage}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="将纯中文译文与图内标注图片编译为 XeLaTeX 出版级 PDF")
    parser.add_argument("--book", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument("--title", default="", help="中文封面与页眉标题（默认自动推断）")
    parser.add_argument("--bilingual", action="store_true", help="开启中英对照输出（英文在上、中文在下；公式可二次显示，图表只显示一次）")
    parser.add_argument("--no-cover", action="store_true", help="不嵌入原书封面页")
    parser.add_argument("--raw-figures", action="store_true", help="使用原始裁切图而非图内标注图")
    parser.add_argument("--latex-equations", action="store_true", help="禁用原页矢量公式裁切，强制全部使用 MinerU OCR 的 LaTeX 公式")
    parser.add_argument("--no-compile", action="store_true", help="仅生成 .tex 文件不调用 xelatex")
    args = parser.parse_args()

    work = job_dir(args.book, args.job)
    meta = load_json(work / "job.json")
    manifest = {row["fig_id"]: row for row in load_json(work / "figures_manifest.json")}
    ann_path = work / "figure_annotations.json"
    annotations = load_json(ann_path) if ann_path.is_file() else {}

    # Prefer translated_draft.md (clean anchors before HTML card injection); fallback to translated.md
    draft_path = work / "translated_draft.md"
    if not draft_path.is_file():
        raise FileNotFoundError(
            f"未找到 {draft_path}。请先完成第 5 步翻译（或确认 translated_draft.md 存在）。"
        )
    md_text = draft_path.read_text(encoding="utf-8")

    # Infer readable Chinese title
    if args.title:
        zh_title = args.title
    else:
        pretty_book = args.book.upper().replace("DELFT3D-", "Delft3D-")
        zh_title = f"{pretty_book} 用户手册（纯中文译本）"
    pages_spec = meta.get("pages_spec", "")
    subtitle = f"中文精译版 · 对应原书物理页码：{pages_spec}" if pages_spec else "中文精译版"

    src_pdf = Path(meta.get("source_pdf", ""))
    # Extract original cover page from source PDF
    has_cover = False
    if not args.no_cover:
        has_cover = extract_cover_pdf(src_pdf, work / "cover.pdf")

    # Load verbatim English references (from parsed/references.json or MinerU raw content_list)
    references = load_references(work)
    cite_linker = CitationLinker(references) if references else None

    # Build native PDF TOC oracle (prevents numbered list items like '1 Uniform profile' from becoming fake chapters)
    toc_oracle = PdfTocOracle(src_pdf)

    # Recover original figure numbers (Figure 3.1 -> 图 3.1) from MinerU image_caption or source PDF
    orig_fig_caps = load_original_figure_captions(work, manifest, src_pdf)
    if orig_fig_caps:
        with_num = sum(1 for v in orig_fig_caps.values() if v.get("fig_num"))
        print(f"[OK] 自动匹配原书图号 {with_num}/{len(manifest)} 张")

    # Build lossless original vector PDF equation bank for pure-math display equations
    eq_bank = None if args.latex_equations else EquationBankBuilder(work, src_pdf, allow_reuse=args.bilingual)

    body_tex, _ = markdown_to_latex_body(
        md_text,
        manifest=manifest,
        annotations=annotations,
        work_dir=work,
        prefer_annotated=not args.raw_figures,
        references=references,
        cite_linker=cite_linker,
        eq_bank=eq_bank,
        toc_oracle=toc_oracle,
        orig_fig_caps=orig_fig_caps,
        bilingual=args.bilingual,
    )
    if eq_bank is not None:
        eq_pdf = eq_bank.save_and_close()
        if eq_pdf is not None:
            size_mb = eq_pdf.stat().st_size / (1024 * 1024)
            print(
                f"[OK] 原页无损矢量公式库已生成 -> {eq_pdf} "
                f"（矢量替换 {eq_bank.matched_count} 个纯数学公式，保留 {eq_bank.fallback_latex_count} 个含中文/文本公式，体积 {size_mb:.2f} MB）"
            )
    if references:
        linked = cite_linker.linked_count if cite_linker else 0
        print(f"[OK] 已保留 {len(references)} 条原版参考文献，自动建立 {linked} 处正文可点击引用跳转")

    tex_content = (
        TEX_TEMPLATE.replace("__PDF_TITLE__", escape_latex(zh_title))
        .replace("__HEADER_TITLE__", escape_latex(zh_title))
        .replace("__COVER_BLOCK__", make_cover_block(has_cover, zh_title, subtitle))
        .replace("__BODY__", body_tex)
    )

    suffix = "bilingual" if args.bilingual else "zh"
    stem = f"{args.book}_{args.job}_{suffix}"
    tex_path = work / f"{stem}.tex"
    tex_path.write_text(tex_content, encoding="utf-8")
    print(f"[OK] XeLaTeX 源文件已生成 -> {tex_path}")

    if args.no_compile:
        return

    xelatex = shutil.which("xelatex") or shutil.which("xelatex.exe") or "/Library/TeX/texbin/xelatex"
    if not Path(xelatex).is_file():
        raise RuntimeError(
            "未找到 xelatex。请安装 TeX Live / MacTeX / MiKTeX，或改用轻量化模式:\n"
            f"  python scripts/06_build_light_pdf.py --book {args.book} --job {args.job}"
        )

    cmd = [xelatex, "-interaction=nonstopmode", "-halt-on-error", tex_path.name]
    for pass_no in (1, 2):
        print(f"[RUN ] XeLaTeX 第 {pass_no}/2 遍编译 ...")
        proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
        if proc.returncode != 0:
            # Show last 35 lines of log for fast debugging
            tail = "\n".join(proc.stdout.splitlines()[-35:])
            raise RuntimeError(f"XeLaTeX 编译失败（第 {pass_no} 遍）:\n{tail}")

    pdf_path = work / f"{stem}.pdf"
    print(f"[OK] 纯中文出版级 PDF 已生成 -> {pdf_path}")


if __name__ == "__main__":
    main()
