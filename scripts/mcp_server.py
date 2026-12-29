#!/usr/bin/env python3
"""
Standard MCP (Model Context Protocol) stdio server for A-Share Assistant v3.5.3.
Zero third-party dependencies (uses Python stdlib only).
Exposes 8 tools with standard MCP annotations, server instructions, JSON Schema bounds,
and bilingual descriptions for AI clients and TDQS compatibility.
Compatible with Cherry Studio, Cursor, Trae, Windsurf, Claude Desktop, Cline, Kimi Code, etc.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
CLI_PATH = Path(__file__).resolve().parent / "assistant_cli.py"
PYTHON_EXE = Path(sys.executable)

STYLE_ENUM = ["conservative", "balanced", "oversold", "momentum", "rotation", "leader"]

SERVER_INSTRUCTIONS = (
    "A-share personalized analysis and risk-control assistant (zero API keys required, read-only research & paper-trading only — "
    "never places real orders). "
    "Workflow: (1) Always call ashare_profile_get first. If configured=false, ask the user the returned onboarding_questions "
    "and save their choices with ashare_profile_set before screening. "
    "(2) Call ashare_market to inspect the HS300 3-tier regime light (green/yellow/red) and check top-level data_quality.warnings. "
    "(3) Call ashare_scan for batch mainboard screening using the user's profile; respect action_advice when the market is red. "
    "(4) Call ashare_diagnose on individual 6-digit stock codes for 4-quarter financials, red flags, 10d technicals, 90d unlocks, "
    "and holder changes. "
    "(5) Use ashare_log_add, ashare_log_review, and ashare_log_close to manage the local paper-trading journal. "
    "Never fabricate prices or financials; always report data_quality warnings honestly."
)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "ashare_profile_get",
        "title": "Get Strategy Profile",
        "description": (
            "Read the user's personalized A-share strategy profile from config/user_profile.json. "
            "Returns {ok, configured, profile_file, profile, available_styles, onboarding_questions}. "
            "Always call this first; if configured=false, interview the user using onboarding_questions "
            "and save their preferences via ashare_profile_set before running ashare_scan. "
            "读取当前用户的专属策略档案（config/user_profile.json）。若 configured=false，请先按返回的引导问题询问用户并调用 ashare_profile_set 保存。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Get Strategy Profile",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "ashare_profile_set",
        "title": "Save Strategy Profile",
        "description": (
            "Save or partially update the user's personalized A-share strategy profile in config/user_profile.json. "
            "Omitted fields preserve existing values (or inherit style preset defaults when style changes). "
            "Subsequent calls to ashare_market, ashare_scan, and ashare_log_* automatically apply this profile. "
            "Rejects invalid numeric ranges with isError=true and a Chinese JSON error before writing. "
            "保存或局部更新用户专属策略档案（资金、分仓、6种风险风格、股价上限、止损止盈、行业排除/偏好、佣金口径等）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "budget": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000000000,
                    "description": "Total available capital in CNY (> 0, e.g. 15000 or 50000). 可用总资金（人民币）。",
                },
                "slots": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "description": "Target maximum concurrent positions (1-20). Omit to auto-suggest from budget. 期望分仓数。",
                },
                "style": {
                    "type": "string",
                    "enum": STYLE_ENUM,
                    "description": (
                        "Strategy preset style: conservative (low_vol_breakout, -5% SL), balanced (trend_pullback, -7% SL), "
                        "oversold (mean_revert, allows 1 slot in red regime), momentum (breakout_momentum, -8% SL), "
                        "rotation (event_rotation_defensive, -7% SL), or leader (mainboard_leader_trend, -9% SL). "
                        "策略风格（6选1）。"
                    ),
                },
                "max_price": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Maximum share price filter in CNY (> 0). Omit to auto-compute from budget/slots. 单股最高股价上限（元）。",
                },
                "stop_loss_pct": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "exclusiveMaximum": 100,
                    "description": "Hard stop-loss percentage (0 < x < 100, e.g. 5, 7, 8). 硬止损百分比。",
                },
                "trailing_trigger_pct": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 500,
                    "description": "Peak unrealized gain percentage that activates trailing take-profit (e.g. 15). 移动止盈触发浮盈百分比。",
                },
                "trailing_drawdown_pct": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "exclusiveMaximum": 100,
                    "description": "Drawdown percentage from peak gain that triggers trailing take-profit lock (e.g. 8). 移动止盈回撤百分比。",
                },
                "cooldown_days": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 250,
                    "description": "Trading-day cooldown warning window after a stop-loss exit (0-250, e.g. 5). 止损后冷静期交易日数。",
                },
                "max_ma20_dev": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 200,
                    "description": "Maximum allowed price deviation above MA20 in % before demoting as chasing (e.g. 8). 偏离MA20防追高上限%。",
                },
                "max_20d_gain": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 500,
                    "description": "Maximum allowed trailing 20-day gain in % before demoting as chasing (e.g. 40). 近20日涨幅防追高上限%。",
                },
                "industry_cap": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "description": "Maximum stocks allowed from the same sector in scan results (1-20, default 1). 同行业最多入选只数。",
                },
                "exclude_industries": {
                    "type": "string",
                    "description": "Comma-separated industry keywords to exclude (e.g. '银行,地产'). Pass empty string '' to clear. 排除行业（逗号分隔）。",
                },
                "prefer_industries": {
                    "type": "string",
                    "description": "Comma-separated industry keywords to prioritize (e.g. '电子,医药'). Pass empty string '' to clear. 偏好行业（逗号分隔）。",
                },
                "commission_rate": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 0.05,
                    "description": "One-way broker commission rate as a decimal (e.g. 0.00025 for 2.5 bps). 单边佣金率。",
                },
                "commission_min": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1000,
                    "description": "Minimum one-way commission in CNY (set 0 for 免五/no-minimum brokers, default 5). 单边最低佣金（免五填0）。",
                },
                "respect_regime": {
                    "type": "boolean",
                    "description": "Whether to tighten max open slots under HS300 yellow/red regime lights (default true). 是否按沪深300红黄绿灯动态控仓。",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Save Strategy Profile",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "ashare_market",
        "title": "Market Regime & Sectors",
        "description": (
            "Fetch today's China A-share market overview: HS300 3-tier regime light (green/yellow/red) dynamically scaled "
            "to the user's saved slot count and style, real-time snapshots of 4 major indices (SSE, SZSE, ChiNext, CSI300), "
            "and top hot sectors. Always inspect top-level data_quality (e.g. hot_sectors_stale=true means DangInvest snapshot is stale, not live). "
            "获取今日 A 股沪深300三档红黄绿灯、四大指数实时快照与热门板块（含顶层 data_quality 陈旧提示）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Market Regime & Sectors",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "ashare_scan",
        "title": "Scan Mainboard Candidates",
        "description": (
            "Run a batch liquidity scan across China A-share mainboard stocks using the user's personalized strategy profile "
            "(all override arguments are optional). Separates results into strict_buy_candidates (excludes chase_warning tickers), "
            "pullback_watch_demoted (triggered entry but chased past MA20/20d gain caps), and near_signal_watchlist. "
            "Includes 4-layer industry fallback (cache -> Eastmoney -> Sina -> CNINFO), sector caps/filters, suggested lots, "
            "action_advice (warns when market is red light), and data_quality warnings. Use ashare_diagnose next for deep single-stock checks. "
            "按用户专属策略档案批量扫描主板高流动性股票，自动执行防追高分池、多源行业兜底与仓位换算。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "top_n": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5000,
                    "description": "Number of highest-liquidity mainboard stocks to pre-screen (1-5000, default 350). 初筛主板流动性前N只。",
                    "default": 350,
                },
                "style": {
                    "type": "string",
                    "enum": STYLE_ENUM,
                    "description": "Optional one-off override for strategy style. 临时覆盖策略风格。",
                },
                "budget": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000000000,
                    "description": "Optional one-off override for total capital in CNY (> 0). 临时覆盖总预算（人民币）。",
                },
                "slots": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "description": "Optional one-off override for max concurrent positions (1-20). 临时覆盖基础分仓数。",
                },
                "max_price": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Optional one-off override for maximum share price in CNY (> 0). 临时覆盖单股最高股价。",
                },
                "max_ma20_dev": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 200,
                    "description": "Optional one-off override for max % deviation above MA20 (0-200). 临时覆盖偏离MA20上限%。",
                },
                "max_buys": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Maximum number of stocks returned in strict_buy_candidates (1-50, default 5). 严格买点池最多返回只数。",
                    "default": 5,
                },
                "max_20d_gain": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 500,
                    "description": "Optional one-off override for trailing 20-day gain anti-chase cap in %. 临时覆盖近20日防追高涨幅阈值%。",
                },
                "industry_cap": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "description": "Optional one-off override for max stocks per sector (1-20). 临时覆盖同行业最多入选只数。",
                },
                "exclude_industries": {
                    "type": "string",
                    "description": "Optional comma-separated sectors to exclude for this scan only. 临时覆盖排除行业（逗号分隔）。",
                },
                "prefer_industries": {
                    "type": "string",
                    "description": "Optional comma-separated sectors to prioritize for this scan only. 临时覆盖偏好行业（逗号分隔）。",
                },
                "respect_regime": {
                    "type": "boolean",
                    "description": "Set false to ignore HS300 red/yellow light slot tightening for this scan only. 是否按大盘红黄绿灯控仓。",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Scan Mainboard Candidates",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "ashare_diagnose",
        "title": "Diagnose Single A-Share Stock",
        "description": (
            "Deep single-stock risk and fundamental audit for one A-share ticker (unlike ashare_scan which screens a batch). "
            "Accepts a 6-digit code or prefixed/suffixed format (e.g. '000001', 'sh600519', '600519.SH'); rejects invalid formats with isError=true. "
            "Returns: real-time quote, stock name and industry (4-layer fallback), latest 4 quarters financials with automatic red flags "
            "(negative non-GAAP net profit, >=30% YoY net profit drop), last 10 trading days technical indicators (MyTT), "
            "recent announcements/news (distinguishing 'empty' from 'partial'/'source_failed'), upcoming 90-day lockup expirations, "
            "past 90-day major shareholder changes, and top-level data_quality.warnings. "
            "单只 A 股全面诊断与排雷取数（实时价、近4期财报与红灯、近10日技术指标、公告新闻、90天解禁与增减持及顶层 data_quality）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": (
                        "Required A-share stock code: 6 digits, optionally prefixed with SH/SZ/BJ or suffixed with .SH/.SZ/.BJ/.XSHG/.XSHE "
                        "(e.g. '000001', 'sh600519', '600519.SH'). 6位A股代码。"
                    ),
                },
                "news_days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 366,
                    "description": "Lookback window in calendar days for company news and announcements (1-366, default 14). 查询最近N天公告/新闻。",
                    "default": 14,
                },
            },
            "required": ["code"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Diagnose Single A-Share Stock",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "ashare_log_add",
        "title": "Add Paper-Trading Entry",
        "description": (
            "Append a new stock observation record (status='watching') to the local paper-trading journal (journal/observation_log.json). "
            "Does NOT execute any real brokerage order. Automatically fetches the live price if price is omitted, calculates cost_cny "
            "(100 shares per lot), sets default stop_loss using the user's profile stop_loss_pct if omitted, resolves industry metadata, "
            "and returns cooldown_warning if the stock was stopped out within the user's cooldown_trading_days window. "
            "Returns {ok, added, total_records, cooldown_warning?}. Validates code format and positive numeric bounds before writing. "
            "将股票加入本地模拟观察账本（自动按个人档案计算止损价并检查止损冷静期；不执行真实交易）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": (
                        "Required 6-digit A-share code (accepts SH/SZ/BJ prefix or .SH/.SZ/.BJ suffix, e.g. '000001' or '600519.SH'). 6位A股代码。"
                    ),
                },
                "name": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Required stock short name displayed in the journal (e.g. '平安银行'). 股票名称。",
                },
                "price": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Optional entry/reference price in CNY (> 0). Omit to fetch the latest live market price automatically. 参考买入价（留空自动取最新价）。",
                },
                "lots": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100000,
                    "description": "Number of board lots (1 lot = 100 shares, integer >= 1, default 1). 手数（1手=100股）。",
                    "default": 1,
                },
                "stop_loss": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Optional hard stop-loss price in CNY (> 0). Omit to default to entry_price * (1 - profile.stop_loss_pct/100). 参考止损价。",
                },
                "target_price": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Optional target take-profit price in CNY (> 0). 目标止盈价。",
                },
                "reason": {
                    "type": "string",
                    "description": "Optional brief entry thesis or catalyst note saved with the record. 加入观察池的简短理由。",
                    "default": "",
                },
            },
            "required": ["code", "name"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Add Paper-Trading Entry",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "ashare_log_review",
        "title": "Review Paper-Trading Journal",
        "description": (
            "List and evaluate all records in the local paper-trading journal (journal/observation_log.json) without modifying them. "
            "Computes gross and fee-adjusted net returns using the user's broker fee_config (supports 免五 commission_min_cny=0), "
            "win rate, peak gain / max drawdown since entry, and exit alerts in strict priority order: "
            "hard stop-loss > trailing take-profit > active strategy exit signal > continue watching. "
            "复盘并列出本地模拟观察账本全部记录，核算毛/净收益与止损/移动止盈/策略离场提示（只读）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Review Paper-Trading Journal",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "ashare_log_close",
        "title": "Close Paper-Trading Entry",
        "description": (
            "Mark one existing watching entry in journal/observation_log.json as closed (status='closed') and record realized P&L. "
            "Does NOT execute any real brokerage order and does NOT delete history (closed entries stay archived for cooldown and review). "
            "Provide at least one of 'id' (exact record ID from ashare_log_review/ashare_log_add) or 'code' (closes the first watching "
            "entry matching that 6-digit ticker). If both are provided, 'id' is matched first. "
            "Fetches the latest live price automatically if 'price' is omitted. "
            "Returns {ok, closed} including realized_gross_pnl_cny, realized_gross_return_pct, estimated_fee_cny, "
            "realized_net_pnl_cny, and realized_net_return_pct (computed from the user's saved fee_config). "
            "Returns isError=true if neither id nor code is supplied or no matching watching record exists. "
            "结清/平仓本地模拟观察账本中的一条观察中记录，记录毛收益、预估费用与净收益（不删除历史、不执行真实交易）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Record ID returned by ashare_log_add or ashare_log_review (integer >= 1). Provide id OR code (if both set, id takes priority). 观察记录ID（与 code 至少填一个）。",
                },
                "code": {
                    "type": "string",
                    "description": (
                        "6-digit A-share code (supports SH/SZ/BJ prefix or .SH/.SZ/.BJ suffix) to close the first watching entry for that ticker. "
                        "Provide code OR id. 6位A股代码（与 id 至少填一个）。"
                    ),
                },
                "price": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Optional exit price in CNY (> 0). Omit to fetch the latest live market price automatically. 平仓价（留空自动取最新价）。",
                },
                "note": {
                    "type": "string",
                    "description": "Optional exit reason note (include '止损' if closing on a stop-loss so cooldown tracking flags it cleanly). 离场原因备注（填'止损'将自动纳入冷静期提醒）。",
                    "default": "",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Close Paper-Trading Entry",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
]


def run_cli(cli_args: list[str], timeout: int = 180) -> tuple[bool, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [str(PYTHON_EXE), str(CLI_PATH)] + cli_args
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        out = proc.stdout.strip()
        err = proc.stderr.strip()
        if proc.returncode == 0:
            return True, out or json.dumps({"ok": True}, ensure_ascii=False)
        return False, err or out or f"CLI exited with code {proc.returncode}"
    except subprocess.TimeoutExpired:
        return False, f"CLI timed out after {timeout}s"
    except Exception as exc:
        return False, f"CLI execution failed: {exc}"


def dispatch_tool(name: str, args: dict[str, Any]) -> tuple[bool, str]:
    if name == "ashare_profile_get":
        return run_cli(["profile-show"])

    if name == "ashare_profile_set":
        cli_args = ["profile-set"]
        mapping = [
            ("budget", "--budget", float),
            ("slots", "--slots", int),
            ("style", "--style", str),
            ("max_price", "--max-price", float),
            ("stop_loss_pct", "--stop-loss-pct", float),
            ("trailing_trigger_pct", "--trailing-trigger-pct", float),
            ("trailing_drawdown_pct", "--trailing-drawdown-pct", float),
            ("cooldown_days", "--cooldown-days", int),
            ("max_ma20_dev", "--max-ma20-dev", float),
            ("max_20d_gain", "--max-20d-gain", float),
            ("industry_cap", "--industry-cap", int),
            ("exclude_industries", "--exclude-industries", str),
            ("prefer_industries", "--prefer-industries", str),
            ("commission_rate", "--commission-rate", float),
            ("commission_min", "--commission-min", float),
        ]
        for key, flag, caster in mapping:
            if args.get(key) is not None:
                cli_args += [flag, str(caster(args[key]))]
        if args.get("respect_regime") is True:
            cli_args.append("--respect-regime")
        elif args.get("respect_regime") is False:
            cli_args.append("--no-regime")
        return run_cli(cli_args)

    if name == "ashare_market":
        return run_cli(["market"])

    if name == "ashare_scan":
        cli_args = ["scan"]
        if args.get("top_n") is not None:
            cli_args += ["--top-n", str(int(args["top_n"]))]
        if args.get("style") is not None:
            cli_args += ["--style", str(args["style"])]
        if args.get("budget") is not None:
            cli_args += ["--budget", str(float(args["budget"]))]
        if args.get("slots") is not None:
            cli_args += ["--slots", str(int(args["slots"]))]
        if args.get("max_price") is not None:
            cli_args += ["--max-price", str(float(args["max_price"]))]
        if args.get("max_ma20_dev") is not None:
            cli_args += ["--max-ma20-dev", str(float(args["max_ma20_dev"]))]
        if args.get("max_buys") is not None:
            cli_args += ["--max-buys", str(int(args["max_buys"]))]
        if args.get("max_20d_gain") is not None:
            cli_args += ["--max-20d-gain", str(float(args["max_20d_gain"]))]
        if args.get("industry_cap") is not None:
            cli_args += ["--industry-cap", str(int(args["industry_cap"]))]
        if args.get("exclude_industries") is not None:
            cli_args += ["--exclude-industries", str(args["exclude_industries"])]
        if args.get("prefer_industries") is not None:
            cli_args += ["--prefer-industries", str(args["prefer_industries"])]
        if args.get("respect_regime") is False:
            cli_args += ["--no-regime"]
        return run_cli(cli_args, timeout=240)

    if name == "ashare_diagnose":
        code = str(args.get("code", "")).strip()
        if not code:
            return False, "缺少必填参数 code（6位A股代码）"
        cli_args = ["diagnose", code]
        if args.get("news_days") is not None:
            cli_args += ["--news-days", str(int(args["news_days"]))]
        return run_cli(cli_args)

    if name == "ashare_log_add":
        code = str(args.get("code", "")).strip()
        stock_name = str(args.get("name", "")).strip()
        if not code or not stock_name:
            return False, "缺少必填参数 code 或 name"
        cli_args = ["log-add", code, stock_name]
        if args.get("price") is not None:
            cli_args += ["--price", str(float(args["price"]))]
        if args.get("lots") is not None:
            lots_val = int(args["lots"])
            if lots_val < 1:
                return False, "参数 lots 必须为 >= 1 的整数"
            cli_args += ["--lots", str(lots_val)]
        if args.get("stop_loss") is not None:
            cli_args += ["--stop-loss", str(float(args["stop_loss"]))]
        if args.get("target_price") is not None:
            cli_args += ["--target-price", str(float(args["target_price"]))]
        if args.get("reason") is not None:
            cli_args += ["--reason", str(args["reason"])]
        return run_cli(cli_args)

    if name == "ashare_log_review":
        return run_cli(["log-review"])

    if name == "ashare_log_close":
        if args.get("id") is None and not str(args.get("code") or "").strip():
            return False, "请至少提供 id 或 code 参数之一"
        cli_args = ["log-close"]
        if args.get("id") is not None:
            cli_args += ["--id", str(int(args["id"]))]
        if args.get("code") is not None:
            cli_args += ["--code", str(args["code"])]
        if args.get("price") is not None:
            cli_args += ["--price", str(float(args["price"]))]
        if args.get("note") is not None:
            cli_args += ["--note", str(args["note"])]
        return run_cli(cli_args)

    return False, f"未知工具: {name}"


def send_response(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle_message(msg: dict[str, Any]) -> None:
    method = msg.get("method")
    msg_id = msg.get("id")

    if msg_id is None:
        return

    if method == "initialize":
        params = msg.get("params") or {}
        proto = params.get("protocolVersion") or "2024-11-05"
        send_response({
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": "a-share-assistant",
                    "version": "3.5.3",
                },
                "instructions": SERVER_INSTRUCTIONS,
            },
        })
        return

    if method == "ping":
        send_response({"jsonrpc": "2.0", "id": msg_id, "result": {}})
        return

    if method == "tools/list":
        send_response({"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}})
        return

    if method == "resources/list":
        send_response({"jsonrpc": "2.0", "id": msg_id, "result": {"resources": []}})
        return

    if method == "prompts/list":
        send_response({"jsonrpc": "2.0", "id": msg_id, "result": {"prompts": []}})
        return

    if method == "tools/call":
        params = msg.get("params") or {}
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        ok, text = dispatch_tool(tool_name, tool_args)
        send_response({
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "content": [{"type": "text", "text": text}],
                "isError": not ok,
            },
        })
        return

    send_response({
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {
            "code": -32601,
            "message": f"Method not found: {method}",
        },
    })


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            sys.stderr.write(f"[mcp_server] invalid JSON: {exc}\n")
            sys.stderr.flush()
            continue
        if isinstance(msg, dict):
            handle_message(msg)


if __name__ == "__main__":
    main()
