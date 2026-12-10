# trans-folio (v1.0)

> **出版级英文 PDF 智能体翻译 Skill** —— 适用于科研论文（含双栏 IEEE/arXiv 论文）、学术专著、教材与大型工程软件手册。

`trans-folio` 是一套专为现代 AI Agent（Codex、Claude Code、Antigravity、WorkBuddy 等）设计的端到端 PDF 翻译工作流。它彻底解决了传统 PDF 翻译工具常见的**公式 OCR 丢分母/漏分支、图片裁切不全、图内文字无法对照、目录层级错乱、参考文献丢失与跨页大留白**等痛点。

---

## 核心特性

- **100% 零误差原页矢量公式（单/双栏通用）**：纯数学独立公式不再依赖容易出错的公式 OCR，直接从原 PDF 按栏位无损矢量裁切打包为共享字体的 `equations.pdf` 原生嵌入，彻底杜绝漏分母、漏分段分支等隐蔽数学错误。
- **图内零遮挡就地/引线中文贴标**：300 DPI 原页精准裁图 + 跨平台 OCR（macOS 原生 Vision / Windows & Linux RapidOCR），把中文标签贴在对应英文旁边（空白处就地贴标、拥挤处自动扩边拉细引线），**0% 遮挡英文**；代码/终端截图自动保持原样；自动回填原书图号（`图 3.1`）。
- **原书级目录与章节层级**：读取原 PDF 原生书签大纲（`doc.get_toc()`）防止正文编号列表被误判为新章；自动保留原书矢量封面并生成可点击中文目录与插图目录。
- **原版参考文献与可点击引用跳转**：自动提取并原样保留英文参考文献（免翻译、按 `[1]`、`[2]`… 顺序编号），正文自动生成蓝色可点击跳转（兼容 Author-Year 制 `[11] Booij et al., 1999` 与数字制 `[1]`）。
- **模式灵活**：
  - **模式 A（默认）**：直接使用当前 Agent 所选模型完成读图与翻译，**零额外大模型 API 费用**；
  - **模式 B（外部 API）**：支持任意 OpenAI 兼容厂商（DeepSeek / OpenAI / Gemini / OpenRouter / 阿里云百炼 / 本地 Ollama 等）无人值守批跑大部头书籍。
- **引擎灵活**：默认 **XeLaTeX 出版级排版**（保留 `.tex` 源文件），同时提供 **轻量化模式**（无需安装 4GB TeX Live，采用规范 A4 12pt/19mm HTML 经 Chrome/Edge 导出）。
- **纯中文 & 中英对照双输出**：默认输出纯中文竖向单栏 PDF；加 `--bilingual` 可导出段落级中英对照（**英文在上、中文在下**，公式可二次显示以保连贯，图/表只显示一次）。

---

## 一句话安装到你的 Agent 软件

### 方式 1：直接发一句话给 Agent 自动安装（最推荐）
把下面这句话直接粘贴发送给你的 AI Agent（Codex / Claude Code / Antigravity / WorkBuddy 等），它会自动克隆安装到对应 Skills 目录并帮你做完环境体检：

```text
请帮我安装 GitHub 仓库 https://github.com/liwo7202-max/trans-folio 作为我的本地 Skill，安装完成后运行它的 scripts/00_check_env.py 帮我检查电脑环境，并指导我配置好 .env 隐藏文件。
```

### 方式 2：使用 Agent Skills CLI
```bash
npx skills add liwo7202-max/trans-folio
```

### 方式 3：手动克隆到对应 Agent 的 Skills 目录
```bash
# Codex / OpenAI Agents
git clone https://github.com/liwo7202-max/trans-folio.git ~/.codex/skills/trans-folio

# Claude Code
git clone https://github.com/liwo7202-max/trans-folio.git ~/.claude/skills/trans-folio

# Antigravity / 通用项目级 .agents/skills
git clone https://github.com/liwo7202-max/trans-folio.git .agents/skills/trans-folio
```

安装完成后，在对话中**显式提及 `trans-folio`** 即可触发（平时普通翻译不会误触发）：
> “请用 `trans-folio` 帮我把 `/path/to/paper.pdf` 翻译成纯中文 PDF。”  
> “请用 `trans-folio`（轻量化模式 + 中英对照）翻译 `/path/to/manual.pdf` 的第 1–30 页。”

---

## 环境与密钥准备（首次使用必读）

1. **Python 3.10+**：安装核心依赖 `pip install -r requirements.txt`（Windows / Linux 还需 `pip install -r requirements-ocr.txt` 启用图内贴标 OCR）。
2. **MinerU Cloud Token（强烈推荐，免费申请）**：前往 [mineru.net](https://mineru.net) 申请 API Token 并填入隐藏文件 `.env`（不会找隐藏文件？请看 [docs/ENV_SETUP.md](docs/ENV_SETUP.md) 含 macOS / Windows / Linux 图文级步骤）。
3. **排版引擎（二选一）**：
   - **出版级模式（默认）**：安装本地 TeX 环境（macOS: MacTeX / Windows & Linux: TeX Live 或 MiKTeX）；
   - **轻量化模式（免装 TeX）**：只需本机已有 Chrome 或 Edge 浏览器即可。
4. **一键环境体检**：
   ```bash
   python scripts/00_check_env.py
   python scripts/00_check_env.py --inspect /path/to/your.pdf
   ```

> 若计划使用 **模式 B（外部大模型 API 批跑）**，请阅读 [docs/MODEL_API_GUIDE.md](docs/MODEL_API_GUIDE.md)，或直接在对话中让 Agent 帮你配置并测试 `.env`。

---

## 轻量化模式 vs 出版级 XeLaTeX 模式对比

| 对比维度 | 出版级模式（`06_build_tex.py`，默认） | 轻量化模式（`06_build_light_pdf.py`） |
| :--- | :--- | :--- |
| 本地依赖 | TeX Live / MacTeX / MiKTeX（~4GB） | 仅需本机 Chrome / Edge（免装 TeX） |
| 页面规格 | A4 竖向单栏、12pt 小四正文、19–21mm 边距 | A4 竖向单栏、12pt 小四正文、19–20mm 边距 |
| 独立公式 | 原页无损矢量 PDF 嵌入（`equations.pdf`） | 300 DPI 原页无损高清公式图嵌入（`equations_png/`） |
| 图内中文贴标 | 支持（`figures_annotated/`，0% 遮挡英文） | 支持（`figures_annotated/`，0% 遮挡英文） |
| 封面 / 目录 / 文献跳转 | 原书矢量封面 + 自动目录/插图目录 + 可点击跳转 | 原书高清封面 + 自动目录 + 可点击跳转 |
| 保留中间源文件 | `.tex` + `.md` | `.html` + `.md` |

---

## 目录结构

```text
trans-folio/
├── SKILL.md                    # Agent Skill 入口定义与执行协议
├── README.md                   # 项目说明与快速上手
├── LICENSE                     # MIT 开源协议
├── .env.example                # 环境变量配置模板（复制为隐藏文件 .env 使用）
├── requirements.txt            # 核心跨平台 Python 依赖
├── requirements-ocr.txt        # Windows / Linux RapidOCR 依赖
├── docs/
│   ├── ENV_SETUP.md            # 三端环境安装与隐藏文件 .env 详细教学
│   └── MODEL_API_GUIDE.md      # 模式 B 各大模型厂商 API 配置指南
├── rules/
│   ├── translation-rules.md    # 原汁原味忠实翻译与双语对照规范
│   └── figure-rules.md         # 300 DPI 裁图与图内零遮挡标注规范
├── glossary/
│   ├── default.json            # 通用空术语表模板
│   └── presets/
│       └── delft3d.json        # 领域术语表示例（Delft3D 水动力/波浪）
└── scripts/
    ├── 00_check_env.py         # 环境体检 + PDF 预检 + 模式 B 连通测试
    ├── 01_slice_pdf.py         # 物理页切片与审校页图渲染
    ├── 02_parse_mineru.py      # MinerU Cloud / 本地兜底解析（含文献/图注/公式坐标）
    ├── 03_crop_figures.py      # 300 DPI 原页裁图与贴边质检
    ├── 04_annotate_figures.py  # 模式 B 多模态读图标注
    ├── ocr_engine.py           # 跨平台 OCR（macOS Vision / RapidOCR）
    ├── 04b_render_figure_overlays.py  # 图内零遮挡就地/引线中文贴标
    ├── 05_translate_md.py      # 模式 A 装配 / 模式 B 分块翻译（含 --bilingual）
    ├── equation_bank.py        # 单/双栏通用原页无损矢量公式库构建器
    ├── 06_build_tex.py         # 出版级 XeLaTeX PDF 编译器
    └── 06_build_light_pdf.py   # 轻量化 HTML->Chrome/Edge PDF 编译器
```

---

## 开源协议与第三方声明

- 本项目代码采用 **MIT License** 开源。
- 第三方依赖提醒：[PyMuPDF](https://pymupdf.readthedocs.io/) 采用 AGPL-3.0 协议；[MinerU](https://mineru.net) 云端 API 需遵守其平台服务条款；请勿将受版权保护的商业 PDF 原书或译本提交到公开仓库。
