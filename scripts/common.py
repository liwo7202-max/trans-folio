"""Shared cross-platform helpers for trans-folio v1.0."""

from __future__ import annotations

import json
import os
import platform
import re
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
USER_CONFIG_ENV = Path.home() / ".config" / "trans-folio" / ".env"


def _parse_env_file(target: Path) -> None:
    if not target.is_file():
        return
    for raw_line in target.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ and val != "":
            os.environ[key] = val


def load_dotenv(env_path: Path | None = None) -> list[Path]:
    """Load key=value pairs without overriding existing OS environment variables.

    Search order (first non-empty value wins):
      1. Existing OS environment variables
      2. Explicit env_path or <skill-root>/.env
      3. User-level hidden config: ~/.config/trans-folio/.env
    """
    loaded: list[Path] = []
    candidates = [env_path] if env_path else [PROJECT_ROOT / ".env", USER_CONFIG_ENV]
    for p in candidates:
        if p and p.is_file():
            _parse_env_file(p)
            loaded.append(p)
    return loaded


LOADED_ENV_FILES = load_dotenv()


def safe_slug(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value):
        raise ValueError(f"非法标识符（仅允许英文、数字、点、下划线、连字符）: {value}")
    return value


def job_dir(book: str, job: str, workspace_root: Path | None = None) -> Path:
    base = workspace_root or Path(os.environ.get("TRANS_FOLIO_WORKSPACE") or (PROJECT_ROOT / "workspaces"))
    return base / safe_slug(book) / safe_slug(job)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_page_spec(spec: str, total_pages: int) -> list[int]:
    """Parse 1-based page specification like '1-10,15,20-25' or 'all'."""
    if spec.strip().lower() == "all":
        return list(range(1, total_pages + 1))
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_str, b_str = part.split("-", 1)
            a, b = int(a_str), int(b_str)
            if not (1 <= a <= b <= total_pages):
                raise ValueError(f"页范围越界: {part} (总页数 {total_pages})")
            pages.extend(range(a, b + 1))
        else:
            p = int(part)
            if not (1 <= p <= total_pages):
                raise ValueError(f"页码越界: {p} (总页数 {total_pages})")
            pages.append(p)
    unique = sorted(set(pages))
    if not unique:
        raise ValueError("未指定有效页码")
    return unique


def get_llm_config(vision: bool = False) -> tuple[str, str, str]:
    """Return (api_key, base_url, model) for Mode B external API calls."""
    api_key = (
        os.environ.get("LLM_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    ).strip()
    if not api_key:
        raise RuntimeError(
            "未检测到模式 B 的 API Key（LLM_API_KEY / DEEPSEEK_API_KEY / OPENAI_API_KEY）。\n"
            "若使用模式 A（默认），请直接由当前 Agent 模型完成读图与翻译；\n"
            "若使用模式 B，请参考 docs/ENV_SETUP.md 与 docs/MODEL_API_GUIDE.md 在 .env 中配置密钥。"
        )
    base_url = (
        os.environ.get("LLM_BASE_URL")
        or os.environ.get("DEEPSEEK_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.deepseek.com/v1"
    ).strip()
    base_model = (
        os.environ.get("LLM_MODEL")
        or os.environ.get("DEEPSEEK_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or "deepseek-flash"
    ).strip()
    if vision:
        model = (os.environ.get("LLM_VISION_MODEL") or base_model).strip()
    else:
        model = base_model
    return api_key, base_url, model


def load_glossary(glossary_arg: str = "", work_dir: Path | None = None) -> dict[str, str]:
    """Load merged domain glossary terms (default + optional preset/custom + workspace glossary)."""
    terms: dict[str, str] = {}

    def merge_file(p: Path) -> None:
        if p.is_file():
            data = load_json(p)
            t = data.get("terms", data) if isinstance(data, dict) else {}
            if isinstance(t, dict):
                terms.update({str(k): str(v) for k, v in t.items()})

    merge_file(PROJECT_ROOT / "glossary" / "default.json")
    if glossary_arg:
        cand = Path(glossary_arg).expanduser()
        if cand.is_file():
            merge_file(cand)
        else:
            preset = PROJECT_ROOT / "glossary" / "presets" / f"{glossary_arg}.json"
            if preset.is_file():
                merge_file(preset)
            else:
                raise FileNotFoundError(f"找不到指定术语表或预设: {glossary_arg}")
    if work_dir:
        merge_file(work_dir / "glossary.json")
    return terms


def find_cjk_font() -> Path | None:
    """Locate a crisp CJK TrueType/OpenType font across macOS, Windows, and Linux."""
    sys_name = platform.system()
    candidates: list[str] = []
    if sys_name == "Darwin":
        candidates = [
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
            "/System/Library/Fonts/Supplemental/Songti.ttc",
            "/Library/Fonts/Arial Unicode.ttf",
        ]
    elif sys_name == "Windows":
        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        candidates = [
            str(win_fonts / "msyh.ttc"),
            str(win_fonts / "msyhbd.ttc"),
            str(win_fonts / "simhei.ttf"),
            str(win_fonts / "simsun.ttc"),
        ]
    else:
        candidates = [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/opentype/fandol/FandolHei-Regular.otf",
        ]
    for c in candidates:
        p = Path(c)
        if p.is_file():
            return p
    return None
