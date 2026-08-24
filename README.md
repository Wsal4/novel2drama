# Novel2Drama · 小说改 AI 短剧/漫剧剧本工作台

**English / 中文**

Turn a novel into AI short-drama / comic-drama scripts with a local Web workbench. Based on an industry-consensus SOP pipeline, it generates decomposition, scripts, storyboards, and image-prompt packs in one click, with editable storyboards.

把小说变成 AI 短剧/漫剧剧本的本地 Web 工作台。基于行业共识的 SOP 流水线，一键生成拆解、剧本、分镜表、生图提示词包，分镜表支持可视化编辑。

---

## Features · 功能特性

- **Seven-stage SOP pipeline · 七阶段 SOP 流水线**
  - Stage 0 Director Card · 阶段0 导演指令卡：全局风格锚点，注入后续所有阶段，保证全片风格统一
  - Stage 1 Decomposition · 阶段1 拆解：提取人设 / 场景 / 冲突 / 情绪四要素，长文分块并发 + 全局合并，自动输出推荐分集数
  - Stage 1p Episode Plan · 分集大纲规划：中观剧情锚点，可手动重新规划
  - Stage 2 Script · 阶段2 剧本：黄金3秒钩子 + 每30秒一个冲突 + 结尾悬念，心理描写自动转动作+画外音；注入三层上下文（导演指令卡 + 本集大纲 + 逐集记忆）
  - Stage 3 Storyboard · 阶段3 分镜：标准分镜表（镜号/时长/景别/画面描述/动作/台词/音效），每镜 3-8 秒，特写 ≥40%
  - Stage 4 Prompt Pack · 阶段4 提示词：固定风格前缀 + 角色特征一致 + 限制词，可直接用于即梦/可灵/Seedance 等工具
  - Scoring · 评分系统：按 8 个维度专业评分（钩子/节奏/冲突/悬念/台词/可视觉化/人设/爆款潜力）
- **Episode Memory · 逐集记忆系统**：每集生成后自动提取四类结构化记忆（角色状态 / 剧情推进 / 钩子台账 / 文风偏好），跨集注入上下文，解决长剧人物剧情脱节；天然兼容断点续跑与按集重跑
- **Admin Console · 后台管理**：`/admin` 提供站点设置、项目记录、用户与积分管理
- **Accounts & Credits · 账号与积分**：SQLite 支撑的用户注册、API Key 管理、积分扣费体系
- **Batch import · 文件批量导入**：一次上传最多 10 个 txt/md/docx，按文件名自然排序自动识别顺序
- **API auto-adapt · API 自动适配**：内置 DeepSeek / Kimi / 通义 / 智谱 / OpenAI / 豆包等服务商，按 Key 特征自动识别并回填 API 地址与模型名
- **Storyboard editor · 分镜表可视化编辑**：点击单元格直接改，导出时保留修改
- **Export · 导出**：Markdown / JSON / 全流程文档
- **Zero third-party dependencies · 零第三方依赖**：后端 Python 标准库，前端原生 JS，无框架
- Compatible with any OpenAI-protocol endpoint · 兼容任意 OpenAI 协议接口

---

## Quick Start · 快速开始

### Option A: Python source · Python 源码运行

```bash
# Requires Python 3.8+ · 要求 Python 3.8+
python server.py
```

Browser opens http://127.0.0.1:8000 automatically (disable with `N2D_NO_BROWSER=1`).
浏览器自动打开 http://127.0.0.1:8000（可用 `N2D_NO_BROWSER=1` 关闭）。

Fill in your LLM API Key in the top-right corner (DeepSeek by default; Base URL and model are editable), paste the novel text, and click "Generate All".
在右上角填写你的 LLM API Key（默认 DeepSeek 接口，可修改 Base URL 与模型名），粘贴小说原文，点「一键生成全部」。

### Option B: Desktop client · 桌面端

- `python desktop.pyw` — Tkinter management console that starts the service in-process
- `Novel2Drama.exe` — single-file executable, no Python required; double-click to run (database is written next to the exe under `data\`)

### Environment variables · 环境变量

| Variable · 变量 | Default · 默认 | Description · 说明 |
|---|---|---|
| `LLM_API_KEY` | *(empty)* | API key, overrides page input · 覆盖页面填写的 Key |
| `LLM_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI-compatible Base URL · OpenAI 兼容接口地址 |
| `LLM_MODEL` | `deepseek-chat` | Model name · 模型名 |
| `PORT` | `8000` | HTTP port · 监听端口 |
| `N2D_NO_BROWSER` | *(unset)* | `1` to disable auto-opening browser · 设为 1 禁止自动打开浏览器 |

```bash
export LLM_API_KEY=sk-xxxx
export LLM_BASE_URL=https://api.deepseek.com/v1
export LLM_MODEL=deepseek-chat
python server.py
```

---

## Seven-Stage Methodology · 七阶段方法论（内置提示词模板）

| Stage · 阶段 | Goal · 目标 | Key rules · 关键规则 |
|---|---|---|
| 0 导演指令卡 | 全局风格锚点 | 导演视角定义全片风格/节奏/镜头语言，注入所有后续阶段 |
| 1 拆解 | 提取四要素 | 分块同框架提炼 + 全局合并去重，末尾输出推荐分集（约 4 章/集） |
| 1p 分集大纲 | 中观剧情规划 | 每集大纲（冲突/钩子/收尾），可重新规划 |
| 2 剧本 | 短剧化改编 | 三层上下文（导演卡+本集大纲+逐集记忆）；黄金3秒、每30秒1信息点、结尾悬念、台词≤15字 |
| 3 分镜 | 可视化分镜表 | 每镜3-8秒、特写≥40%、画面描述可直接生图 |
| 4 提示词 | 生图/生视频提示词 | 景别+场景+角色+动作+表情+风格+画质，全片角色一致 |
| 评分 | 质量评估 | 8 维度评分（钩子/节奏/冲突/悬念/台词/可视觉化/人设/爆款潜力）+ 改进建议 |

---

## Directory Structure · 目录结构

```
novel2drama/
├── server.py        # HTTP service (stdlib http.server) · HTTP 服务（标准库）
├── db.py            # SQLite: users/credits/history/api_keys/settings · 数据层
├── sop.py           # SOP prompt templates + scoring · 提示词模板 + 评分模板
├── llm.py           # OpenAI-compatible LLM calls (urllib) · LLM 调用
├── analyze.py       # File parsing / chapter detection / chunking · 文件解析
├── memory.py        # Per-episode structured memory · 逐集记忆系统
├── desktop.pyw      # Tkinter management console · 桌面管理端
├── desktop.vbs      # No-console launcher · 无黑窗启动器
├── Novel2Drama.exe  # Single-file executable · 单文件 exe（免 Python）
├── data/            # Auto-created at runtime (SQLite db + memory) · 运行时自动生成
└── static/
    ├── index.html   # Main page (vanilla JS) · 主页面
    ├── app.js       # Frontend logic · 前端逻辑
    ├── admin.html   # Admin console · 后台管理页
    └── admin.js     # Admin logic · 后台逻辑
```

---

## Deploying Elsewhere · 部署到新环境

1. **Get the code · 获取代码**：`git clone https://github.com/Wsal4/novel2drama.git`
2. **Choose runtime · 选运行方式**：Python 3.8+ → `python server.py`；无 Python → 双击 `Novel2Drama.exe`
3. **Configure API · 配 API**：页面右上角填写，或设环境变量（见上表）
4. **Data directory · 数据目录**：`data/` 由服务启动时自动创建，无需手动准备；如需迁移数据，复制整个 `data/` 目录即可
5. **Network · 网络**：默认监听 `127.0.0.1:8000`，仅本机可访问；需局域网/公网访问时，请改绑定地址为 `0.0.0.0` 或使用 Nginx / Caddy 反向代理

> Note · 注意：`Novel2Drama.exe` and `dist/Novel2Drama.exe` are duplicate builds; keeping one is enough.
> 提示：根目录 `Novel2Drama.exe` 与 `dist/Novel2Drama.exe` 为重复构建产物，保留一个即可。

---

## Toolchain Handoff · 工具链衔接（生成后）

分镜图与提示词可直接喂给：

- 角色一致性：即梦（基准图+参考图）、MJ `--cref --cw 100`、ComfyUI + IP-Adapter
- 图生视频：可灵、即梦、Seedance、Runway、WAN2.2
- 配音剪辑：剪映智能配音、ElevenLabs + 剪映/CapCut

---

## Copyright Notice · 版权声明

2026 年广电已针对 AI 魔改开展专项治理。请仅使用正版授权或原创小说进行改编，本工具不承担侵权责任。
Authorities have tightened regulation on AI unauthorized adaptation. Please only adapt licensed or original novels. This tool assumes no liability.

## License

MIT
