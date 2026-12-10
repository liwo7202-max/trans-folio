# 环境安装与 `.env` 隐藏文件配置教学（macOS / Windows / Linux）

首次使用 `trans-folio` 前，建议先运行一键体检命令：

```bash
python scripts/00_check_env.py
```

脚本会自动告诉你当前电脑缺什么、该装什么。下面按步骤说明完整配置方法。

---

## 一、安装 Python 依赖

推荐使用 `uv`（极快）或标准 `python -m venv` 创建独立虚拟环境：

### macOS / Linux
```bash
cd /path/to/trans-folio
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 仅 Linux 需要（macOS 自动使用系统原生 Vision OCR，无需安装）：
pip install -r requirements-ocr.txt
```

### Windows (PowerShell)
```powershell
cd C:\path\to\trans-folio
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-ocr.txt
```

---

## 二、获取 MinerU Cloud Token（强烈推荐）

`trans-folio` 使用 MinerU 对复杂 PDF（双栏论文、公式、三线表、参考文献列表、图框坐标）进行高精度版面解析：

1. 打开 [https://mineru.net](https://mineru.net) 注册并登录账号；
2. 进入控制台的 **API Token 管理** 页面，新建并复制你的 Token（个人账号通常提供充足的免费解析额度）；
3. 将 Token 填入下文的 `.env` 隐藏文件即可。

> 若暂未申请，第 2 步可临时加 `--mode fallback-local` 使用本机 PyMuPDF 兜底跑通流程，但复杂公式与双栏论文强烈建议配置 `MINERU_TOKEN`。

---

## 三、如何找到并编辑隐藏文件 `.env`（重点教学！）

`.env` 以英文句点 `.` 开头，在 macOS、Linux 和部分 Windows 设置中**默认是隐藏文件**，很多新手复制后在文件夹里“找不到它”。

### 存放位置二选一（系统会自动按顺序查找）
1. **技能根目录**：`<trans-folio>/.env`（最直观）
2. **用户级持久隐藏目录（推荐，以后 `git pull` 更新 Skill 绝不会覆盖你的密钥）**：
   - macOS / Linux：`~/.config/trans-folio/.env`
   - Windows：`C:\Users\<你的用户名>\.config\trans-folio\.env`

### 1. macOS 创建与查看 `.env`
- **终端一行创建**（推荐）：
  ```bash
  mkdir -p ~/.config/trans-folio
  cp .env.example ~/.config/trans-folio/.env
  open -e ~/.config/trans-folio/.env
  ```
- **在访达（Finder）中显示隐藏文件**：打开文件夹后按快捷键 **`Command + Shift + .`（句号键）**，即可看到半透明的 `.env` 文件，右键用“文本编辑”或 VS Code 打开填入密钥保存即可。

### 2. Windows 创建与查看 `.env`
- **PowerShell 一行创建**（推荐）：
  ```powershell
  New-Item -ItemType Directory -Force "$env:USERPROFILE\.config\trans-folio" | Out-Null
  Copy-Item .env.example "$env:USERPROFILE\.config\trans-folio\.env"
  notepad "$env:USERPROFILE\.config\trans-folio\.env"
  ```
- **在文件资源管理器中显示隐藏文件**：
  1. 打开文件夹顶部菜单 **查看（View） → 显示（Show）**；
  2. 同时勾选 **「隐藏的项目（Hidden items）」** 与 **「文件扩展名（File name extensions）」**（避免记事本不小心保存成 `.env.txt`！）；
  3. 用记事本或 VS Code 打开 `.env` 粘贴密钥并保存。

### 3. Linux 创建与查看 `.env`
```bash
mkdir -p ~/.config/trans-folio
cp .env.example ~/.config/trans-folio/.env
nano ~/.config/trans-folio/.env   # 或使用 vim / code
ls -la ~/.config/trans-folio      # 用 -a 查看隐藏文件
```

### 安全提醒
- **切勿**将 `.env` 提交到 Git 仓库（`.gitignore` 已默认屏蔽）；
- **切勿**在聊天记录、GitHub Issue 或截图中粘贴明文 API Key。

---

## 四、排版引擎安装（二选一）

### 选项 A：出版级 XeLaTeX 模式（默认，效果最佳）
- **macOS**：安装 [MacTeX](https://www.tug.org/mactex/)（或 `brew install --cask mactex-no-gui`）。
- **Windows**：安装 [TeX Live](https://www.tug.org/texlive/) 或 [MiKTeX](https://miktex.org/)（MiKTeX 建议开启自动安装缺失宏包）。
- **Linux (Ubuntu/Debian)**：
  ```bash
  sudo apt update
  sudo apt install texlive-xetex texlive-lang-chinese texlive-latex-extra fonts-noto-cjk
  ```

### 选项 B：轻量化模式（免装 4GB TeX Live）
无需安装任何 TeX 套件！只要本机已安装 **Google Chrome** 或 **Microsoft Edge**（或 Linux 上的 `chromium`），第 6 步直接运行：
```bash
python scripts/06_build_light_pdf.py --book <book> --job <job> --title "<中文书名>"
```
即可导出同样规范（A4 竖向、19mm 边距、12pt 小四正文、300 DPI 原页无损公式图、图内零遮挡标注、可点击目录与文献跳转）的纯中文或中英对照 PDF。
