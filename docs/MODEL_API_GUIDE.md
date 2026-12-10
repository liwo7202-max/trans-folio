# 模式 B：外部大模型 API 配置指南

`trans-folio` 默认使用 **模式 A**（直接使用你当前 Agent 软件里选定的模型，无需任何额外大模型 API Key）。

当你计划无人值守批量翻译 200–800 页的大部头书籍/手册，或者希望把翻译任务交给更高性价比的专用模型时，可以启用 **模式 B**。

---

## 一、推荐配置方式：让当前 Agent 帮你在 `.env` 中配置

由于各家厂商的 `BASE_URL`、模型名和视觉能力差异较大，你**无需手查文档**：
1. 在本地隐藏文件 `.env` 中先填好你的 `LLM_API_KEY`（不要把 Key 直接发在聊天框里）；
2. 在对话中告诉当前 Agent：
   > “我要在 `trans-folio` 中启用模式 B，使用的是 `<厂商名称，例如 DeepSeek / 阿里云百炼 / OpenRouter / OpenAI>`，已在 `.env` 填好 `LLM_API_KEY`，请按 `docs/MODEL_API_GUIDE.md` 帮我补全 `.env` 中的 `LLM_BASE_URL` 和 `LLM_MODEL` 并运行连通性测试。”
3. Agent 会自动修改 `.env` 的非密钥字段并运行：
   ```bash
   python scripts/00_check_env.py --test-api
   ```

---

## 二、主流兼容厂商参考表（OpenAI Chat Completions 协议）

| 厂商 | `LLM_BASE_URL` | 推荐 `LLM_MODEL` | 读图视觉能力（第 4 步） |
| :--- | :--- | :--- | :--- |
| **DeepSeek 官方** | `https://api.deepseek.com/v1` | `deepseek-flash`（推荐，性价比极高） | 原生多模态，可直接兼任读图与翻译 |
| **OpenAI 官方** | `https://api.openai.com/v1` | `gpt-4o-mini` / `gpt-4.1-mini` | 原生多模态 |
| **Google Gemini (OpenAI 兼容)** | `https://generativelanguage.googleapis.com/v1beta/openai/` | `gemini-2.5-flash` | 原生多模态 |
| **OpenRouter 聚合** | `https://openrouter.ai/api/v1` | 任意路由模型 ID（如 `deepseek/deepseek-chat`） | 若文本模型不支持视觉，请另设 `LLM_VISION_MODEL` |
| **阿里云百炼 (DashScope)** | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` / `qwen-turbo` | 读图请设 `LLM_VISION_MODEL=qwen-vl-max` |
| **硅基流动 (SiliconFlow)** | `https://api.siliconflow.cn/v1` | `deepseek-ai/DeepSeek-V3` | 读图请设 `LLM_VISION_MODEL=Qwen/Qwen2.5-VL-72B-Instruct` |
| **本地 Ollama** | `http://localhost:11434/v1` | 本地已拉取模型名（Key 可填 `ollama`） | 需拉取带视觉能力的模型（如 `qwen2.5vl`） |

---

## 三、`.env` 填写示例

```env
# MinerU 解析 Token
MINERU_TOKEN=你的_MinerU_Token

# 模式 B 外部模型配置
LLM_API_KEY=sk-你的密钥
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-flash

# 可选：如果文本模型不支持看图，单独指定一个视觉模型用于第 4 步读图标注
# LLM_VISION_MODEL=qwen-vl-max
```

> **提示**：你也可以混用模式 A 和模式 B——例如第 4 步读图让当前 Agent（模式 A）亲自看图写 `figure_annotations.json`，第 5 步大批量正文翻译用模式 B 跑 `05_translate_md.py`，全流程断点缓存完全互通。
