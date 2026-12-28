---
name: a-share-smallcap-advisor
description: A股小资金稳健选股、沪深300三档红黄绿灯仓位控制、同行业分散、防追高、近4期财报排雷诊断与模拟观察账本（含手续费估算、-7%硬止损、5日止损冷静期、移动止盈与策略离场）。适配 Kimi、DeepSeek、豆包、通义千问、Cherry Studio、Cursor、Claude、ChatGPT、Gemini 等任意 AI。
---
# a-share-smallcap-advisor

面向小资金（1-2万元）和新手观察期的 A 股稳健分析与风控工作流（v3.4）。所有规则以真实 A 股交易逻辑为核心，不盲目拟合历史参数，结合本地免费数据脚本与实时联网舆情核查，覆盖沪深300三档红黄绿灯仓位控制、同行业分散、防追高限幅、近4期财报与事件排雷以及果断止损止盈。

> 提示：运行 `一键安装环境.bat` 后，会自动将下方 `__INSTALL_DIR__` 替换为实际解压路径，并生成 `SKILL_通用AI指令.md`、`a-share-smallcap-advisor-skill.zip` 与 `mcp_config_本地MCP配置.json`。

## 数据获取方式（按你当前所用的 AI 自动选择其一）

- **方式 A（标准本地 MCP 工具，推荐 Cherry Studio / Cursor / Trae / Windsurf / Claude Desktop / Cline / Kimi Code）**：
  优先直接调用已挂载的 MCP 工具：`ashare_market`、`ashare_scan`、`ashare_diagnose`、`ashare_log_add`、`ashare_log_review`、`ashare_log_close`。
- **方式 B（本地终端 CLI，推荐 Kimi Code / Claude Code / Codex / OpenCode / Antigravity 等编程 Agent）**：
  直接运行：
  - 工作目录：`__INSTALL_DIR__`
  - Python 解释器：Windows `__INSTALL_DIR__\.venv\Scripts\python.exe` / macOS·Linux `__INSTALL_DIR__/.venv/bin/python`
  - 统一入口脚本：`__INSTALL_DIR__\scripts\assistant_cli.py`
  - 观察账本文件：`__INSTALL_DIR__\journal\observation_log.json`
  - Windows PowerShell 先设置 UTF-8：`$env:PYTHONUTF8=1; [Console]::OutputEncoding = [System.Text.Encoding]::UTF8`
- **方式 C（纯网页 / App AI，如 Kimi 网页版、DeepSeek、豆包、通义千问、元宝、ChatGPT、Gemini）**：
  用户可双击 `启动股票分析助手(通用模式).bat` 生成并复制包含实时 JSON 数据的提示词。若当前环境没有本地执行权限，直接基于用户粘贴的 JSON 数据，配合你自带的联网搜索能力完成分析。

## When to Use

- 用户要求看今天 A 股大盘红黄绿灯、走势、热门板块或市场情绪
- 用户要求按稳健趋势策略筛选适合小资金（默认总预算 15000 元、最多 3 仓、同行业限 1 只、单价 <= 50 元、MA20 偏离度 <= 8%）的 A 股候选
- 用户提供一只 A 股代码或名称，要求诊断、财报排雷或评估买卖时机
- 用户要求把看好的股票记入观察账本、平仓结清，或复盘观察期内的胜率、扣费后净盈亏与卖出/止损信号

## Steps

1. **看大盘三档红黄绿灯与板块（Market Check）**
   调用 `ashare_market` 或运行 `assistant_cli.py market`（或读取用户粘贴的 JSON），获取沪深300 vs. MA20/MA60 及 MA20 斜率的三档红黄绿灯状态、四大指数实时快照和热门板块（若快照数据过期，用联网搜索补全当日热门板块与市场主线）：
   - **绿灯（`close >= MA20`）**：趋势偏多，正常最多 **3 仓**（默认每仓约 5,000 元）
   - **黄灯（`close < MA20`，但守住 `MA60` 且 `MA20` 近 5 日未下行）**：防守最多 **1 仓**
   - **红灯（跌破 `MA20` 且跌破 `MA60` 或 `MA20` 近 5 日下行）**：**0 仓**，空仓休息只看不动

2. **小资金稳健选股与三池分流（Candidate Scan）**
   调用 `ashare_scan` 或运行 `assistant_cli.py scan --top-n 350 --budget 15000 --slots 3 --max-price 50 --max-ma20-dev 8`。
   脚本自动完成：
   - **350 只高流动性主板初筛**（过滤 ST/停牌/高价股），输出三张表：
     - `strict_buy_candidates`（严格买点池，最多 5 只）：触发趋势回踩/启动买点且偏离 MA20 `<= 8%`。
     - `pullback_watch_demoted`（防追高降级池，最多 5 只）：触发买点但偏离 MA20 `> 8%`，自动降级为“等回踩不追”。
     - `near_signal_watchlist`（临近买点备选池，最多 5 只）：上升趋势健康、距 MA20 在 `0%~4.5%`、RSI `40~65`、近 20 日涨幅 `<=40%`、正在回踩蓄势的标的。
   - **同行业最多选 1 只**，避免小资金扎堆押在单一板块。
   - 按目标分仓金额自动换算 `suggested_lots`（建议买几手），并根据大盘红黄绿灯自动收紧当前可开仓数。
   - **防追高铁律**：偏离 MA20 超过 8% 或次日高开超 3% 一律不追；近 20 日涨幅超过 40% 的标的额外标记 `chase_warning: true`。

   拿到列表后，挑选 **3-5 只**（优先从严格买点池选；不足时从临近买点备选池补足）进入第 3 步做个股财报与事件排雷。

3. **个股诊断、财报体检与组合排雷（Diagnose & Risk Audit）**
   调用 `ashare_diagnose` 或运行 `assistant_cli.py diagnose <6位代码>` 获取最新价、**近 4 期核心财报（营收/归母净利同比、扣非净利、ROE、资产负债率及自动财务红灯）**、近 10 日技术指标、近期公告、未来 90 天解禁计划和近 90 天股东增减持。
   同时配合联网搜索核查大股东质押率、行业景气度及近期舆情风险。
   按以下红线标示风险等级：
   - **高风险（一票否决）**：ST/退市风险、审计非标、最新财报扣非净利润为负或归母净利同比暴跌 >= 30%、未来90天大额解禁占流通盘 > 10%、控股股东高比例质押（>= 50%）、减持计划叠加业绩下修，或近 20 日暴涨 > 40% 且无基本面支撑。
   - **中风险（需谨慎观察）**：未来90天解禁占流通盘 5%-10%、短期涨幅过大远离20日均线（RSI > 75）、近期有重要股东减持。
   - **低风险（正常跟踪）**：无上述明显雷区，财报健康、趋势结构清晰。

4. **输出结构化结论**
   面向新手，用通俗中文分 4 块给出结论：
   - **一句话结论**：值得加入观察池 / 临近买点重点跟踪 / 存在风险建议回避（明确标注大盘红黄绿灯状态、建议手数、所需金额与默认 -7% 防守止损价）。
   - **财报与排雷体检**：近 4 期营收/净利/扣非状态、解禁、减持、公告与质押核查结果（无数据如实说明，不编造）。
   - **技术面与位置**：均线趋势、MACD/RSI 强弱、关键支撑位与压力位。
   - **逻辑与催化**：结合联网信息总结核心驱动与潜在分歧。

5. **记录、果断离场与扣费复盘（Observation Journal & Exit Alerts）**
   - 加入观察池：调用 `ashare_log_add` 或运行 `assistant_cli.py log-add <代码> <名称> --lots <建议手数> --stop-loss <参考止损> --reason "<简短理由>"`（未填止损价时自动按买入价 -7% 设置；若该股在最近 5 个交易日内刚止损离场，会自动返回 `cooldown_warning` 冷静期提醒）。
   - 复盘与卖出检查：调用 `ashare_log_review` 或运行 `assistant_cli.py log-review`，自动核算每只观察股的**毛收益与扣费后净收益**（默认万2.5佣金单边最低5元 + 双边过户费万0.1 + 卖出印花税千0.5，免五账户可在 `scripts/assistant_cli.py` 的 `FEE_CONFIG` 中将 `commission_min_cny` 设为 `0`），按优先级给出离场提示：
     1. 触发 `-7%` 硬止损线
     2. 触发移动止盈（曾浮盈 >= 15% 且从高点回撤 >= 8%）
     3. 触发策略离场信号（破慢线或 RSI 过热）
     4. 趋势正常，继续观察
   - 模拟平仓：调用 `ashare_log_close` 或运行 `assistant_cli.py log-close --code <代码> --note "<离场原因>"`。

## Gotchas

- 永远不要凭记忆猜测当前股价或指标，必须先调用 MCP 工具 / 运行本地脚本 / 基于用户粘贴的真实 JSON 数据。
- 若脚本因数据源波动返回部分空值或错误，如实向用户说明缺失项，并用联网搜索补全关键公告和财务信息。
- 每次分析末尾保持客观克制：本分析基于公开数据与规则化筛查生成，仅供观察学习与模拟验证，不构成真实投资建议。
