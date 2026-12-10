#!/usr/bin/env python3
"""Step 4 (Mode B): Use a multimodal OpenAI-compatible model to read cropped figures
and generate structured Chinese annotations for visible in-image text (for Step 4b
zero-occlusion in-image overlay rendering).

In Mode A (default), the active Agent reads figures directly and writes
`figure_annotations.json` using the exact same JSON schema.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
from pathlib import Path

from openai import OpenAI

from common import get_llm_config, job_dir, load_glossary, load_json, save_json

SYSTEM_PROMPT = """你是一位精通科研论文、学术专著与工程软件技术文档审校的多模态专家。
你的任务是读取英文 PDF 文献/手册中的一张插图，在不改动原图的前提下，为帮助读者**理解图表信息与软件操作**，生成简洁、精准的图内文字中文对照标注。

必须严格返回合法 JSON 对象，结构如下：
{
  "image_type": "gui_screenshot" | "diagram_or_chart" | "code_or_config" | "no_text",
  "skip": false,
  "brief_zh": "一句话概括该图内容（15-40字，不含句号）",
  "items": [
    {"location": "区域或位置（如：顶部菜单/按钮/横轴/纵轴/图例/节点/标注）", "en": "图中单个清晰可见的英文标签原文", "zh": "简洁精准的中文含义（尽量控制在 2-12 字）"}
  ]
}

核心分类与过滤规则：
1. `code_or_config`（代码截图、配置文件片段、终端/命令行输出、纯 ASCII 数据清单）：**保持代码原样，不逐词翻译**，直接设 `"image_type": "code_or_config", "skip": true, "items": []`（仅填 `brief_zh` 概括用途）。
2. `no_text`（纯照片、无有效英文文字或仅有纯数字刻度/图标）：设 `"image_type": "no_text", "skip": true, "items": []`。
3. `gui_screenshot`（软件界面/对话框截图）：聚焦于学习软件操作所需的菜单项、选项卡、参数栏、复选框、下拉选项和按钮；忽略窗口标题栏本地路径、版本号/版权栏等无关信息。
4. `diagram_or_chart`（科研曲线图/架构流程图/原理示意图/地图）：提取坐标轴名称、图例、核心流程节点与标注文字；**每条 `en` 尽量对应图中单个独立文本块**，不要用斜杠把远距离的多个标签合并成一条。
5. 只提取图片中真实清晰可见的文字，绝不编造；看不清的标注 "[字迹过小待核]"。
6. 参数名、变量符号或专有缩写保留英文并简释中文含义；仅输出 JSON，不要附加任何多余说明。"""


def encode_image_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def extract_json_obj(raw: str) -> dict:
    raw = raw.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise ValueError(f"模型未返回合法 JSON: {raw[:200]}")
    return json.loads(m.group(0))


def main() -> None:
    parser = argparse.ArgumentParser(description="模式 B：调用多模态 API 生成图内文字中文对照 JSON（支持断点续跑）")
    parser.add_argument("--book", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument("--glossary", default="", help="可选术语表路径或 presets 名称（如 delft3d）")
    parser.add_argument("--force", action="store_true", help="忽略已有缓存，重新标注所有图片")
    args = parser.parse_args()

    work = job_dir(args.book, args.job)
    manifest = load_json(work / "figures_manifest.json")
    glossary = load_glossary(args.glossary, work_dir=work)
    glossary_hint = "\n".join(f"- {k}: {v}" for k, v in list(glossary.items())[:50])

    out_path = work / "figure_annotations.json"
    annotations: dict[str, dict] = load_json(out_path) if (out_path.is_file() and not args.force) else {}

    api_key, base_url, model = get_llm_config(vision=True)
    client = OpenAI(api_key=api_key, base_url=base_url)

    for idx, fig in enumerate(manifest, start=1):
        fig_id = fig["fig_id"]
        if fig_id in annotations:
            print(f"[SKIP] ({idx}/{len(manifest)}) {fig_id} 已有标注缓存")
            continue
        png_rel = fig.get("png_path")
        if not png_rel or not (work / png_rel).is_file():
            print(f"[WARN] ({idx}/{len(manifest)}) {fig_id} 缺少裁切图片，跳过")
            continue

        b64 = encode_image_b64(work / png_rel)
        caption_en = fig.get("caption_en", "")
        user_text = (
            f"图片编号: {fig_id}（原书第 {fig['orig_page']} 页）\n"
            f"原书图注: {caption_en or '（无）'}\n"
            + (f"参考术语表:\n{glossary_hint}\n\n" if glossary_hint else "\n")
            + "请识别图中清晰可见的英文文字并输出中文对照 JSON。"
        )

        print(f"[RUN ] ({idx}/{len(manifest)}) 正在读图标注 {fig_id} (p.{fig['orig_page']}) ...")
        resp = client.chat.completions.create(
            model=model,
            temperature=0.1,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_text},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                    ],
                },
            ],
        )
        raw_reply = resp.choices[0].message.content or ""
        parsed = extract_json_obj(raw_reply)
        parsed["orig_page"] = fig["orig_page"]
        parsed["caption_en"] = caption_en
        annotations[fig_id] = parsed
        save_json(out_path, annotations)

    print(f"[OK] 图内文字中文对照 JSON 已保存 -> {out_path}")


if __name__ == "__main__":
    main()
