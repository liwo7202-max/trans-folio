# 精准裁图与图内零遮挡中文贴标规范（trans-folio v1.0）

## 1. 300 DPI 原页精准裁图（Step 3）

- 不直接信任解析器导出的低清位图，统一依据 MinerU 解析出的 `bbox` 用 PyMuPDF 在原 PDF 页面按 **300 DPI + 5pt 安全白边**重新渲染裁切，确保位图与叠加矢量箭头、坐标轴和标注 100% 完整。
- 脚本自动执行白边贴边检测；标记为 `needs_visual_audit: true` 的异常图需对照 `audit_pages/` 视觉复核，必要时修正 `bbox` 后重跑 `--apply-fixes`。

---

## 2. 四类图片分类与过滤策略（Step 4）

每张图在 `figure_annotations.json` 中必须归为以下四类之一：

| `image_type` | 适用场景 | `skip` | 处理规则 |
| :--- | :--- | :---: | :--- |
| `gui_screenshot` | 软件界面、菜单、对话框截图 | `false` | 提取操作相关的菜单项、选项卡、参数栏与按钮；忽略本地路径、版本号与版权栏 |
| `diagram_or_chart` | 科研曲线图、架构流程图、示意图、地图 | `false` | 提取坐标轴、图例、关键节点与标注；**每条 `en` 对应图中单个独立文本块**，避免用斜杠合并远距离标签 |
| `code_or_config` | 代码截图、配置文件、终端/命令行输出、数据清单 | `true` | **保持代码原样，不逐词翻译**，设 `"items": []`（仅填写 `brief_zh`） |
| `no_text` | 纯照片、无有效英文文字或仅纯数字刻度 | `true` | 设 `"items": []`（仅填写 `brief_zh`） |

---

## 3. 图内零遮挡就地 / 引线贴标（Step 4b）

- 由 `ocr_engine.py`（macOS 原生 Vision / Windows & Linux `rapidocr-onnxruntime`）获取图中每段英文的精确像素框；
- `04b_render_figure_overlays.py` 严格将所有英文像素框设为**不可侵入禁区**：
  1. 优先在对应英文紧邻空白处就地放置简洁中文标签；
  2. 空间拥挤时自动仅在需要的一侧扩出少量留白，并拉细蓝引线（`●──`）指向原英文边缘；
  3. 保证 **0% 遮挡任何英文字母**，原图清晰度无损保留。
