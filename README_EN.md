# a-share-smallcap-advisor

**Zero LLM API keys · More than raw data · Built-in personalized risk engine & paper-trading journal · Free web AIs + zero-dep stdio MCP (`v3.6`)**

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

<p><a href="./README.md">中文</a> · <strong>English</strong></p>

> [!WARNING]
> **Disclaimer**: Built on free public market-data interfaces and rule-based screening logic for **educational research, programming practice, and paper-trading observation only**. Nothing here constitutes investment advice.

---

## Preview

![Market Regime and Zero-Dep MCP Tools Preview](./assets/demo-market-mcp.svg)

![Diagnose 4Q Financial Audit Preview](./assets/demo-diagnose.svg)

---

## Why This Project?

1. **No hallucinated stock prices or financials**: Local Python scripts fetch real quotes, the latest 4 quarters of financial statements, 90-day lockup expirations, and shareholder changes before handing data to any LLM.
2. **Works with any AI**: Supports **clipboard copy-paste mode** (Kimi, DeepSeek, Doubao, Qwen, ChatGPT, Gemini), a **zero-dependency stdio MCP server** (Cherry Studio, Cursor, Trae, Windsurf, Claude Desktop, Cline, Kimi Code), and **standard `SKILL.md` / `AGENTS.md`**.
3. **Zero paid API keys**: Relies purely on free public A-share data sources with built-in risk controls tailored for small-capital beginners.
4. **Resilient & tested (`v3.6`)**: Atomic JSON writes, strict zero-NaN JSON serialization, thread-safe parallel fetching, multi-source industry fallback (Eastmoney -> Sina -> CNINFO + 30d cache), full journal CRUD, and cross-platform CI (`ubuntu-latest` Python 3.10–3.12 + `windows-latest` 3.12).

### How Is This Different?

| Approach | Paid LLM API Key | Free Web AIs (Kimi / ChatGPT / Gemini) | Built-in Risk Engine & Journal | Setup |
| :--- | :--- | :--- | :--- | :--- |
| Raw data-only A-share MCPs | Depends on client | No copy-paste workflow | No (raw quotes only; LLM improvises rules) | Medium |
| Heavy multi-agent frameworks (e.g. TradingAgents) | Required | No | Research-focused; heavier deployment | High |
| **a-share-smallcap-advisor** | **Not required ($0)** | **Native 1-click prompt export** | **HS300 3-tier light + 6 styles + anti-chase + 4Q audit + fee-aware journal** | **Low** |

---

## Quick Start

> Prefer a direct download? Grab the latest `.zip` from the [Releases page](https://github.com/Chen7514/a-share-smallcap-advisor/releases/latest).

### Windows
1. Install **Python 3.10+** (check `Add python.exe to PATH`).
2. Run **`一键安装环境.bat`** (creates `.venv`, installs dependencies, generates personalized `SKILL_通用AI指令.md`, skill zip, and `mcp_config_本地MCP配置.json`, and runs self-checks).
3. Run **`启动股票分析助手(通用模式).bat`** for interactive copy-paste mode, or import the generated MCP config JSON into your MCP client.

### macOS / Linux
```bash
chmod +x setup.sh
./setup.sh
./.venv/bin/python scripts/prompt_exporter.py --interactive
```

### Docker (MCP stdio Server)
Mount `config`, `journal`, and `cache` to persist your strategy profile, paper-trading journal, and industry cache:
```bash
docker build -t a-share-smallcap-advisor .
docker run -i --rm \
  -v "$(pwd)/config:/app/config" \
  -v "$(pwd)/journal:/app/journal" \
  -v "$(pwd)/cache:/app/cache" \
  a-share-smallcap-advisor
```

---

## Exposed MCP Tools (10)

| Tool | Description |
| :--- | :--- |
| `ashare_profile_get` | Read the user's personalized strategy profile (`config/user_profile.json`) or return onboarding questions & 6 strategy styles |
| `ashare_profile_set` | Save custom budget, slots, style (`conservative`/`balanced`/`oversold`/`momentum`/`rotation`/`leader`), max price, stop-loss, industry filters & fees |
| `ashare_market` | HS300 3-tier market regime light scaled to the user's own slots & style, major index snapshots, and hot sectors |
| `ashare_scan` | Mainboard liquidity screener running the user's chosen strategy, anti-chasing cap, and industry exclusions/preferences |
| `ashare_diagnose` | Single-stock 4-quarter financials with red-flag checks, 10d technicals, 90d unlocks & holder changes |
| `ashare_log_add` | Add a stock to the local paper-trading journal (stop-loss % and cooldown follow the user's profile) |
| `ashare_log_review` | Review gross & fee-adjusted net returns, trailing take-profit, and stop-loss / exit alerts |
| `ashare_log_close` | Close a paper-trading record and archive realized P&L |
| `ashare_log_update` | Update note, target price, or custom stop-loss on an existing journal entry |
| `ashare_log_delete` | Delete a mistakenly added journal entry |

---

## Privacy

Personal and host-specific files are excluded by `.gitignore`:
- `config/user_profile.json`
- `journal/observation_log.json`
- `mcp_config.local.json`
- `cache/`, `exports/`, `.venv/`

---

## Glama MCP Directory

This server is listed on [Glama](https://glama.ai/mcp/servers/Chen7514/a-share-smallcap-advisor), where you can:
- Browse all 10 exposed MCP tools and review its quality score
- Test the server online using [MCP Inspector](https://glama.ai/mcp/inspector)

<a href="https://glama.ai/mcp/servers/Chen7514/a-share-smallcap-advisor">
  <img width="380" height="200" src="https://glama.ai/mcp/servers/Chen7514/a-share-smallcap-advisor/badge" alt="a-share-smallcap-advisor MCP server" />
</a>

---

## License & Attribution

- Core wrapper scripts & MCP server: **MIT License** ([LICENSE](./LICENSE)).
- Upstream data fetcher & baseline strategy library: [shouldnotappearcalm/a-share-skill](https://github.com/shouldnotappearcalm/a-share-skill) (**MIT License**, see [repos/a-share-skill/LICENSE](./repos/a-share-skill/LICENSE) and [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)).
