---
name: trans-folio
description: >-
  Publication-grade English-to-Chinese PDF translator for academic papers, books,
  and technical manuals (v1.0). ONLY activate when the user explicitly mentions
  "trans-folio" (or explicitly requests running the trans-folio PDF translation
  workflow). Preserves original cover, native TOC hierarchy, lossless original
  vector equations (single & double column), zero-occlusion in-image Chinese
  overlays, verbatim numbered references with clickable citation jumps, pure
  Chinese (default) or English-above-Chinese bilingual output, and both XeLaTeX
  and lightweight Markdown/HTML PDF modes.
---

# trans-folio v1.0 — 出版级英文 PDF 翻译 Skill（论文 / 书籍 / 技术手册通用）

> **触发约束**：仅当用户在对话中显式提及 `trans-folio`（或明确要求使用本 Skill 流程翻译 PDF 文献/书籍/手册）时才启动本工作流；日常零散段落翻译不要误触发本流程。

## 核心能力与默认规范

1. **适用范围广**：支持科研论文（含 IEEE / Elsevier / arXiv 双栏论文）、学术专著、教材与软件工程手册。
2. **双执行模式**：
   - **模式 A（默认）**：直接使用当前 Agent 软件中所选模型亲自完成第 4 步读图与第 5 步翻译，**无需配置任何外部大模型 API Key**（仅需 `MINERU_TOKEN`）。
   - **模式 B（外部 API 批跑）**：当用户明确要求调用外部大模型 API（如 DeepSeek、OpenAI、OpenRouter、阿里云百炼等）无人值守批跑大部头书籍时启用；请主动阅读 `docs/MODEL_API_GUIDE.md` 并协助用户在隐藏文件 `.env` 中完成配置与连通性测试（`00_check_env.py --test-api`）。
3. **双排版引擎**：
   - **出版级引擎（默认，XeLaTeX）**：`06_build_tex.py`，自动保留原书矢量封面、生成可点击中文目录与插图目录、启用真正浮动排版、纯数学独立公式直接原页无损矢量裁切打包为 `equations.pdf`（支持单栏书与双栏论文，100% 零公式 OCR 误差），并保留可编辑 `.tex` 源文件。
   - **轻量化引擎（免装 TeX Live）**：`06_build_light_pdf.py`，当用户本机未安装 TeX Live 或明确要求轻量化时使用；采用规范化 A4 竖向单栏 HTML（19mm 边距、12pt 小四正文、1.65 行高、300 DPI 原页无损公式图与图内标注图）经本机 Chrome/Edge 导出 PDF。
4. **双输出样式（统一 A4 竖向单栏顺序排布）**：
   - **纯中文 PDF（默认）**：原汁原味忠实中文，参数/代码保留英文反引号，GUI 写成「中文（English）」。
   - **中英对照 PDF（`--bilingual`）**：段落级「**英文在上（10.5pt 浅灰）、中文在下（12pt 正黑）**」；独立公式可在英文段与中文段各自显示（复用 `equations.pdf` 零额外体积），**图片、表格、代码块与参考文献只显示一次**。
5. **零妥协细节**：
   - **图片**：300 DPI 原页精准裁图 + 贴边质检 + 跨平台 OCR（macOS 原生 Vision / Windows & Linux `rapidocr-onnxruntime`）实现**图内就地/引线零遮挡中文贴标**；代码/终端图保持原样不逐词翻译；自动回填原书图号（`图 3.1`）。
   - **层级**：`PdfTocOracle` 读取原书 PDF 原生大纲（`doc.get_toc()`）防止正文编号列表被误判为新章；无书签论文自动启用单调编号防假章兜底。
   - **文献**：自动提取原版英文参考文献（免翻译、原样保留并按 `[1]`、`[2]`… 顺序编号），自动建立正文「`[编号] 原样`」或 `[1]` 可点击超链接跳转。

---

## Agent 标准执行指令（必须按序执行）

> 以下所有命令均以本 `SKILL.md` 所在目录（`<SKILL_DIR>`）为基准路径，严禁写死任何用户个人路径。

### 第 0 步：环境体检与 PDF 预检（强制第一步）

每次接单前，必须先运行环境体检与目标 PDF 预检：
```bash
python scripts/00_check_env.py --inspect "<目标PDF路径>"
```
- **若缺少 Python 依赖 / OCR / MinerU Token / XeLaTeX**：不要盲目报错退出，立即参考 `docs/ENV_SETUP.md` 结合用户操作系统（macOS / Windows / Linux）给出清晰的逐步安装与 `.env` 隐藏文件配置指导；若仅缺少 XeLaTeX 但有 Chrome/Edge，主动提示用户可直接启用**轻量化模式**。
- **若用户指定模式 B**：参考 `docs/MODEL_API_GUIDE.md` 协助用户补全 `.env` 中的 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`（绝不要让用户在聊天中直接暴露密钥，引导其填入 `.env`），并运行 `python scripts/00_check_env.py --test-api` 验证连通。
- **自动分卷策略**：若预检显示目标 PDF 超过 **120 页**，按原书大纲章节拆分为若干 80–120 页的子卷（`part1`, `part2`, ...）分别执行第 1–5 步，完成后合并至 `full` 目录统一执行第 6 步编译（`06_build_tex.py` 会自动跨 `part*` 聚合公式库、图号与参考文献）。

### 第 1–3 步：切片 → MinerU 解析 → 300 DPI 精准裁图
```bash
python scripts/01_slice_pdf.py --pdf "<PDF路径>" --book <book-slug> --job <job-slug> --pages <页范围或all>
python scripts/02_parse_mineru.py --book <book-slug> --job <job-slug>
python scripts/03_crop_figures.py --book <book-slug> --job <job-slug> --dpi 300 --margin-pt 5
```
- 建议排除原书第 1 页封面（第 6 步自动无损嵌入）与旧英文目录页（第 6 步自动生成中文目录）。
- 若暂未配 `MINERU_TOKEN`，可临时加 `--mode fallback-local` 试跑，但正式翻译强烈建议配置免费 MinerU Cloud Token。
- 若 `figures_manifest.json` 中有 `needs_visual_audit: true` 的异常图，对照 `audit_pages/` 视觉核查并在需要时修正 `bbox` 后跑 `03_crop_figures.py --apply-fixes`。

### 第 4 步 + 第 4b 步：图内文字标注与零遮挡贴标
- **模式 A（默认）**：由你亲自用读图工具查看 `figures/` 下每张图，严格按 `rules/figure-rules.md` 写入 `figure_annotations.json`（代码/终端截图设 `code_or_config` + `skip: true`；纯图无字设 `no_text` + `skip: true`；其余图每条 `en` 尽量对应单个英文标签）。
- **模式 B**：运行 `python scripts/04_annotate_figures.py --book <book> --job <job>`。
- **执行跨平台 OCR 与零遮挡贴标**：
  ```bash
  python scripts/ocr_engine.py --book <book> --job <job>
  python scripts/04b_render_figure_overlays.py --book <book> --job <job>
  ```
  抽检 `figures_annotated/` 确认 0% 遮挡英文且清晰易读。

### 第 5 步：原汁原味翻译（纯中文 / 中英对照）
先阅读 `rules/translation-rules.md`（若项目有专属术语表则一并加载）。
- **模式 A（默认）**：由你亲自将 `parsed/raw.md` 完整逐段翻译写入 `translated_draft.md`（大文档可分段追加，严禁省略或概括；原样保留 `[[FIG:...]]`、`[[CAP:...]]`、`[[REFERENCES]]`、`<!-- orig_page:N -->`、`<!-- eq:eq_xxxx -->`；若用户要求中英对照，则每段正文按 `:::en\n英文段\n:::\n\n中文段` 格式输出，公式可在两段均保留，图表与代码只留一次；疑点以 `[[ISSUE: ...]]` 附于文末）。然后执行：
  ```bash
  python scripts/05_translate_md.py --book <book> --job <job> --assemble-only
  ```
- **模式 B**：运行 `python scripts/05_translate_md.py --book <book> --job <job>`（中英对照加 `--bilingual`）。

### 第 6 步：导出最终 PDF（XeLaTeX 出版级 或 轻量化模式）
- **出版级 XeLaTeX（默认）**：
  ```bash
  python scripts/06_build_tex.py --book <book> --job <job> --title "<中文书名>" [--bilingual]
  ```
- **轻量化模式（免 TeX Live）**：
  ```bash
  python scripts/06_build_light_pdf.py --book <book> --job <job> --title "<中文书名>" [--bilingual]
  ```
- 完成后抽检 PDF 关键页（封面、目录、插图、公式、表格、参考文献跳转），确认无误后向用户交付 PDF、`.tex`/`.html`、Markdown 及质量核验摘要。
