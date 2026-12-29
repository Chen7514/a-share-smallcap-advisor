# a-share-smallcap-advisor

**无需 LLM API Key · 不只是查数据 · 自带个性化风控与模拟账本 · 网页版 AI 与本地 MCP 双栖（v3.6）**

*Zero LLM API keys · More than raw data · Built-in personalized risk engine & paper-trading journal — works with **free web AIs** (Kimi, DeepSeek, Doubao, Qwen, ChatGPT, Gemini) and **zero-dep local MCP** (Cherry Studio, Cursor, Trae, Claude Desktop, Kimi Code).*

<p>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/MCP-Stdio%20Zero--Dep-6366F1?style=flat-square" alt="MCP Zero-Dep" />
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-22C55E?style=flat-square" alt="Cross-Platform" />
  <img src="https://img.shields.io/badge/License-MIT-0EA5E9?style=flat-square" alt="MIT License" />
  <a href="https://github.com/Chen7514/a-share-smallcap-advisor/actions/workflows/ci.yml"><img src="https://github.com/Chen7514/a-share-smallcap-advisor/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/Chen7514/a-share-smallcap-advisor/releases/latest"><img src="https://img.shields.io/github/v/release/Chen7514/a-share-smallcap-advisor?style=flat-square&amp;color=2563EB" alt="Latest Release" /></a>
  <a href="https://github.com/Chen7514/a-share-smallcap-advisor/stargazers"><img src="https://img.shields.io/github/stars/Chen7514/a-share-smallcap-advisor?style=flat-square&amp;color=F59E0B" alt="GitHub Stars" /></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-chen7514-a-share-smallcap-advisor-52fcb507"><img src="https://mcp-index.tensorblock.co/v1/servers/github-chen7514-a-share-smallcap-advisor-52fcb507/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
  <a href="https://glama.ai/mcp/servers/Chen7514/a-share-smallcap-advisor"><img src="https://glama.ai/mcp/servers/Chen7514/a-share-smallcap-advisor/badges/score.svg" alt="Glama MCP Score" /></a>
</p>

<p><strong>中文</strong> · <a href="./README_EN.md">English</a></p>

> [!WARNING]
> **免责声明**：本项目基于公开免费行情/财报数据接口与规则化风控逻辑构建，**仅供量化学习、编程研究与模拟盘观察验证，不构成任何真实投资建议或荐股服务**。股市有风险，决策需谨慎。

---

## 运行效果预览

![Market Regime and Zero-Dep MCP Tools Preview](./assets/demo-market-mcp.svg)

![Diagnose 4Q Financial Audit Preview](./assets/demo-diagnose.svg)

---

## 为什么做这个项目？

用 AI 分析 A 股通常有两个痛点：
1. **大模型容易编造股价和财报** —— 本项目先由本地 Python 脚本抓取真实行情、近 4 期财报、解禁与增减持数据，再交给 AI 解读与联网核查。
2. **很多 Skill 只绑定单一平台** —— 本项目采用**AI 无关架构**，同时提供 **通用剪贴板模式 + 零依赖标准 MCP + 通用 Skill/AGENTS.md + 可选云端桥接**，无论你用什么 AI 都能直接上手。

### 和常见 A 股 AI 工具有什么区别？

| 方案类型 | LLM API Key 成本 | 网页版 AI（Kimi / 豆包等） | 内置风控与模拟账本 | 上手门槛 |
| :--- | :--- | :--- | :--- | :--- |
| 纯数据型 A 股 MCP（如各类 AKShare 封装） | 需依赖 MCP 客户端 | 不支持直接复制投喂 | 无（只透传行情，买卖靠 AI 临场发挥） | 中 |
| 重型多 Agent 投研框架（如 TradingAgents 类） | 需自备付费 API Key | 不支持 | 偏研究辩论，需自行搭建配置 | 较高 |
| **本项目 a-share-smallcap-advisor** | **零成本（无需 API Key）** | **原生支持一键复制提示词** | **自带红黄绿灯 + 6 套策略 + 防追高 + 财报排雷 + 含费账本** | **低（双击即用）** |

---

## 架构一览

```mermaid
flowchart LR
    U["用户"] --> M1["方案1: 通用剪贴板模式<br/>prompt_exporter.py"]
    U --> M2["方案2: 标准本地 MCP<br/>mcp_server.py (零依赖, 10 Tools)"]
    U --> M3["方案3: Agent Skill / AGENTS.md<br/>SKILL.md"]
    M1 --> CLI["scripts/assistant_cli.py<br/>(v3.6 并行抓取与个性化风控引擎)"]
    M2 --> CLI
    M3 --> CLI
    CLI --> UP["repos/a-share-skill<br/>(MIT 免费数据与趋势策略)"]
    CLI --> J["journal/observation_log.json<br/>(本地模拟观察账本)"]
    M1 -. "Ctrl+V" .-> AI1["Kimi / DeepSeek / 豆包 / 通义千问"]
    M2 -. "stdio JSON-RPC" .-> AI2["Cherry Studio / Cursor / Trae / Claude"]
    M3 -. "Skill" .-> AI3["Kimi Code / Claude Code / Codex / Gemini"]
```

---

## 你平时用什么 AI？直接选对应方案

| 你常用的 AI / 客户端 | 推荐方案 | 上手难度 |
| :--- | :--- | :--- |
| **Kimi 网页版/App、DeepSeek、豆包、通义千问、元宝、ChatGPT、Gemini** | **方案 1：通用剪贴板模式**（本地抓数据 → 自动复制提示词 → 切到 AI 按 Ctrl+V / Cmd+V） | ⭐ 零配置 |
| **Cherry Studio（接任意 API）、Cursor、Trae、Windsurf、Claude Desktop、Cline、Kimi Code** | **方案 2：标准本地 MCP 直连**（导入自动生成的 MCP JSON，AI 自动调 10 个本地工具） | ⭐⭐ 一次导入 |
| **Kimi Code、Claude Code、Codex、OpenCode、Antigravity、Gemini CLI** | **方案 3：通用 Skill / AGENTS.md**（直接打开仓库目录，或导入生成的 SKILL_通用AI指令.md） | ⭐⭐ 开箱即用 |
| **Gemini 网页版 / Claude.ai / ChatGPT / Open WebUI**（可选远程直连） | **方案 4：云端远程连接桥**（使用 npx -y gemini-local-master-hub，需 Node.js 18+） | ⭐⭐⭐ 进阶可选 |

---

## 快速开始

> 不熟悉 Git？直接前往 [Releases 页面](https://github.com/Chen7514/a-share-smallcap-advisor/releases/latest) 下载最新的 .zip 压缩包，解压即可使用。

### Windows
1. 确保已安装 **Python 3.10+**（安装时勾选 `Add python.exe to PATH`）。
2. 双击 **`一键安装环境.bat`**（自动创建 `.venv`、优先清华源装依赖、初始化空白账本、生成带真实路径的 `SKILL_通用AI指令.md` / `a-share-smallcap-advisor-skill.zip` / `mcp_config_本地MCP配置.json` 并运行自检）。
3. 双击 **`启动股票分析助手(通用模式).bat`** 即可开始！

### macOS / Linux
```bash
chmod +x setup.sh
./setup.sh
./.venv/bin/python scripts/prompt_exporter.py --interactive
```

### Docker（MCP stdio 服务）
建议挂载 `config`、`journal`、`cache` 三个目录以持久化个人策略档案、模拟账本和行业缓存：
```bash
docker build -t a-share-smallcap-advisor .
docker run -i --rm \
  -v "$(pwd)/config:/app/config" \
  -v "$(pwd)/journal:/app/journal" \
  -v "$(pwd)/cache:/app/cache" \
  a-share-smallcap-advisor
```

---

## 暴露的 MCP 工具（10 个）

| 工具名 | 说明 |
| :--- | :--- |
| `ashare_profile_get` | 读取个人策略档案（config/user_profile.json），或返回首次配置问题与 6 种策略风格 |
| `ashare_profile_set` | 保存总资金、仓位数、风格（6 选 1）、最高股价、止损比例、行业排除/偏好与佣金口径 |
| `ashare_market` | 沪深 300 三档红黄绿灯（按个人仓位与风格动态计算）、主要指数快照与热门板块 |
| `ashare_scan` | 主板流动性筛选，执行个人策略、防追高分池与多源行业过滤 |
| `ashare_diagnose` | 单股近 4 期财报体检与红灯检查、近 10 日技术面、90 天解禁与股东增减持 |
| `ashare_log_add` | 将股票加入本地模拟观察账本（止损比例与冷静期跟随个人档案） |
| `ashare_log_review` | 复盘毛收益、含费净收益、移动止盈与止损/离场提醒 |
| `ashare_log_close` | 模拟平仓并归档已实现盈亏 |
| `ashare_log_update` | 修改已有观察记录的备注、目标价或自定义止损比例 |
| `ashare_log_delete` | 删除误录的观察账本记录 |

---

## 核心特性与个性化风控（v3.6）

**不再把资金和策略写死！** 首次使用时会通过简短问答采集你自己的可用资金、期望分仓数、风险风格（6 选 1）、单股最高价、止损比例、行业排除/偏好和券商佣金（是否免五），保存到本地 `config/user_profile.json`，之后所有分析、选股和复盘都严格按你的专属档案运行：

| 模块 | 默认逻辑 |
| :--- | :--- |
| **首次定制专属策略** | 支持 6 种内置策略风格：保守低波型、稳健趋势型、超跌低吸型、波段动量型、强势轮动型、激进龙头型，随时可重新配置 |
| **沪深 300 三档红黄绿灯** | 绿灯（≥ MA20）按你的基础仓位；黄灯（< MA20 但守住 MA60 且 MA20 未下行）减半防守；红灯按风格空仓休息或超跌轻仓试错 |
| **动态分仓与行业定制** | 按你的总资金和仓位自动换算建议手数与股价上限，支持排除不想碰的行业、优先关注偏好行业，并可自定义同行业最多只数；行业接口采用 东财 → 新浪 → 巨潮 多源兜底 + 30 天本地缓存，防止单源断连导致过滤失效 |
| **防追高与三池分流** | 严格买点池、防追高降级池（等回踩不追）、临近买点蓄势池；阈值跟随你的策略风格自动调整 |
| **近 4 期财报与事件排雷** | 营收/归母净利同比、扣非净利、ROE、资产负债率 + 自动财务红灯 + 未来 90 天解禁 + 近 90 天股东增减持 |
| **模拟账本与离场优先级** | 个人硬止损 > 移动止盈 > 当前策略离场信号；支持完整增删改查，止损冷静期与券商手续费（支持免五）均跟随你的档案 |
| **可靠性与并行加速** | 原子 JSON 写盘、零 NaN 严格序列化、线程安全数据提供者、并行行情/财报/复盘抓取与单元测试覆盖 |

---

## 示例输出

```bash
# 查看今日大盘红黄绿灯与指数快照
./.venv/bin/python scripts/assistant_cli.py market

# 复盘本地模拟观察账本
./.venv/bin/python scripts/assistant_cli.py log-review
```

```json
{
  "timestamp": "2026-12-29 10:30:00",
  "market_regime": {
    "index": "沪深300(sh000300)",
    "light_level": "red",
    "light": "红灯(跌破20日线且跌破60日线，空仓休息只看不动)",
    "recommended_max_slots": 0
  },
  "data_quality": {
    "warnings": []
  }
}
```

---

## 项目结构

```text
.
├── scripts/
│   ├── assistant_cli.py        # 统一 CLI 入口（profile-*/market/scan/diagnose/log-*）
│   ├── mcp_server.py           # 零依赖标准 MCP stdio 服务（暴露 10 个工具）
│   └── prompt_exporter.py      # 跨平台剪贴板导出器 + 首次配置引导向导
├── tests/                      # 离线单元测试套件（CLI / MCP / 导出器）
├── config/                     # 个人策略档案目录（仅追踪空模板 user_profile.example.json）
├── experiments/
│   ├── blind_backtest_1m.py    # 短期盲测脚本
│   └── walkforward_1y.py       # 近一年滚动回测对比脚本（支持 --start-date）
├── repos/a-share-skill/        # 上游 MIT 开源数据与趋势策略库（保留原 LICENSE）
├── journal/                    # 观察账本目录（仅追踪空模板 observation_log.example.json）
├── assets/                     # README 展示预览图
├── SKILL.md                    # 平台无关通用 Skill 模板
├── AGENTS.md                   # 编程 Agent 自动发现说明
├── setup.ps1 / setup.sh        # Windows / macOS·Linux 一键安装与自检脚本
├── Dockerfile / glama.json     # 非 root Docker 镜像与 Glama 索引声明
└── .github/workflows/ci.yml    # 跨平台 CI（Ubuntu 3.10–3.12 + Windows 3.12 单元测试）
```

运行滚动回测（需联网拉取历史行情）：
```bash
python experiments/walkforward_1y.py --start-date 2025-12-01 --top-n 150
```

---

## 常见问题（FAQ）

- **免费数据源偶尔报错或返回空值怎么办？**
  底层依赖 AkShare / 东方财富 / 新浪 / 巨潮资讯等公开免费接口，盘中高峰期或网络波动可能触发限流或字段为空；返回 JSON 中的 `data_quality.warnings` 会明确列出降级或缺失项，建议稍后重试或配合 AI 联网核查。
- **免五账户怎么调整手续费？**
  无需修改源码：在首次引导向导中选择「是（免五）」，或直接运行 `python scripts/assistant_cli.py profile-set --commission-min 0`（也可以在 MCP 对话中让 AI 调用 `ashare_profile_set` 设置 `commission_min=0`）。
- **隐私数据会上传到 GitHub 吗？**
  不会。`.gitignore` 已默认忽略 `journal/observation_log.json`、`config/user_profile.json`、`mcp_config.local.json`、`cache/`、`exports/`、`.venv/` 以及所有包含本机绝对路径的自动生成配置。

---

## Glama MCP 目录与在线检测

本项目已收录至 [Glama MCP Directory](https://glama.ai/mcp/servers/Chen7514/a-share-smallcap-advisor)，你可以在安装前直接：
- 浏览全部 10 个 MCP 工具的参数说明并查看质量评分
- 使用 [MCP Inspector](https://glama.ai/mcp/inspector) 在线测试服务

<a href="https://glama.ai/mcp/servers/Chen7514/a-share-smallcap-advisor">
  <img width="380" height="200" src="https://glama.ai/mcp/servers/Chen7514/a-share-smallcap-advisor/badge" alt="a-share-smallcap-advisor MCP server" />
</a>

---

## 致谢与开源协议

- 本项目核心封装代码采用 **MIT License**（见 [LICENSE](./LICENSE)）。
- 底层免费行情数据与基准趋势策略脚本源自 [shouldnotappearcalm/a-share-skill](https://github.com/shouldnotappearcalm/a-share-skill)（**MIT License**，完整协议见 [repos/a-share-skill/LICENSE](./repos/a-share-skill/LICENSE) 及 [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)）。
- 可选云端远程连接桥参考 [441777523/gemini-local-master-hub](https://github.com/441777523/gemini-local-master-hub)。
