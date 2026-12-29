#!/usr/bin/env python3
"""
Standard MCP (Model Context Protocol) stdio server for A-Share Assistant v3.6.0.
Zero third-party dependencies (uses Python stdlib only).
Exposes 10 tools with standard MCP annotations, server instructions, JSON Schema bounds,
safe argument coercion (never crashes the stdio loop on malformed input), and bilingual descriptions.
Compatible with Cherry Studio, Cursor, Trae, Windsurf, Claude Desktop, Cline, Kimi Code, etc.
"""
from __future__ import annotations

import json
import math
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
    "(5) Manage the local paper-trading journal with ashare_log_add, ashare_log_review, ashare_log_update, ashare_log_close, "
    "and ashare_log_delete (only for mistyped entries). "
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
            "(all override arguments are optional). Separates results into strict_buy_candidates (excludes chase_warning tickers "
            "and includes signal_timing='today'|'prev_day'), pullback_watch_demoted, and near_signal_watchlist. "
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
                    "description": "Optional one-off override for strategy style (also inherits its default risk thresholds unless overridden). 临时覆盖策略风格。",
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
                    "description": "Set false to ignore or true to enforce HS300 red/yellow light slot tightening for this scan only. 是否按大盘红黄绿灯控仓。",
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
            "Returns: summary_flags, real-time quote, stock name and industry (4-layer fallback), latest 4 quarters financials with red flags, "
            "last 10 trading days technical indicators (MyTT), recent announcements/news (distinguishing 'empty' from 'partial'/'source_failed'), "
            "upcoming 90-day lockup expirations, past 90-day major shareholder changes, and top-level data_quality.warnings. "
            "单只 A 股全面诊断与排雷取数（含 summary_flags、实时价、近4期财报与红灯、近10日技术指标、公告新闻、90天解禁与增减持及顶层 data_quality）。"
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
            "Does NOT execute any real brokerage order. Automatically fetches the live price (or history close fallback) if price is omitted, "
            "calculates cost_cny (100 shares per lot), sets default stop_loss using the user's profile stop_loss_pct if omitted, "
            "resolves industry metadata, and returns cooldown_warning if stopped out within cooldown_trading_days. "
            "To edit an existing entry use ashare_log_update; to exit/archive use ashare_log_close. "
            "将股票加入本地模拟观察账本（自动按个人档案计算止损价并检查止损冷静期；不执行真实交易）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Required 6-digit A-share code (accepts SH/SZ/BJ prefix or .SH/.SZ/.BJ suffix, e.g. '000001' or '600519.SH'). 6位A股代码。",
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
                    "description": "Optional entry/reference price in CNY (> 0). Omit to fetch the latest live price automatically. 参考买入价（留空自动取最新价）。",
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
        "name": "ashare_log_update",
        "title": "Update Paper-Trading Entry",
        "description": (
            "Modify an existing watching entry in journal/observation_log.json (e.g. adjust stop_loss, target_price, lots, price, or reason) "
            "without closing or recreating it. Provide 'id' (preferred) or 'code' (matches the first watching entry for that ticker). "
            "Recalculates cost_cny automatically when price or lots changes. Returns {ok, updated}. "
            "修改观察中记录的止损价、目标价、手数、参考价或备注（无需先平仓再重加）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Exact record ID from ashare_log_add / ashare_log_review (provide id OR code; id takes priority). 观察记录ID。",
                },
                "code": {
                    "type": "string",
                    "description": "6-digit A-share code to match the first watching entry (provide code OR id). 6位A股代码。",
                },
                "price": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Optional updated entry/reference price in CNY (> 0). 更新后的买入参考价。",
                },
                "lots": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100000,
                    "description": "Optional updated lot count (1 lot = 100 shares, integer >= 1). 更新后的手数。",
                },
                "stop_loss": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Optional updated hard stop-loss price in CNY (> 0). 更新后的硬止损价。",
                },
                "target_price": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "maximum": 10000,
                    "description": "Optional updated target take-profit price in CNY (> 0). 更新后的目标止盈价。",
                },
                "reason": {
                    "type": "string",
                    "description": "Optional updated thesis/notes text. 更新后的理由备注。",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Update Paper-Trading Entry",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "ashare_log_review",
        "title": "Review Paper-Trading Journal",
        "description": (
            "List and evaluate all records in the local paper-trading journal (journal/observation_log.json) without modifying them. "
            "Computes gross and fee-adjusted net returns using the user's broker fee_config (supports 免五 commission_min_cny=0), "
            "win rate, peak gain / max drawdown since entry, target-price hits, and exit alerts in strict priority order: "
            "hard stop-loss > trailing take-profit > target price hit > active strategy exit signal > continue watching. "
            "复盘并列出本地模拟观察账本全部记录，核算毛/净收益与止损/移动止盈/目标价/策略离场提示（只读）。"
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
            "Mark one existing watching entry in journal/observation_log.json as closed (status='closed') and archive realized P&L. "
            "Does NOT execute any real brokerage order and does NOT delete history (unlike ashare_log_delete, which permanently removes mistyped records). "
            "Provide at least one of 'id' (exact record ID, takes priority and errors if already closed) or 'code' (closes the first watching "
            "entry matching that 6-digit ticker). Fetches the latest live price automatically if 'price' is omitted. "
            "Returns {ok, closed} including realized_gross_pnl_cny, estimated_fee_cny, realized_net_pnl_cny, and realized_net_return_pct. "
            "结清/平仓本地模拟观察账本中的一条观察中记录，记录毛收益、预估费用与净收益（不删除历史、不执行真实交易）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Exact record ID returned by ashare_log_add or ashare_log_review (integer >= 1). Provide id OR code (id takes priority). 观察记录ID（与 code 至少填一个）。",
                },
                "code": {
                    "type": "string",
                    "description": "6-digit A-share code (supports SH/SZ/BJ prefix or .SH/.SZ/.BJ suffix) to close the first watching entry for that ticker. 6位A股代码。",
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
    {
        "name": "ashare_log_delete",
        "title": "Delete Paper-Trading Entry",
        "description": (
            "Permanently delete a single record by exact ID from journal/observation_log.json (intended only for removing mistyped or duplicate entries "
            "so they do not pollute win-rate and P&L stats). For normal exits, always use ashare_log_close instead to preserve history and cooldown tracking. "
            "Returns {ok, deleted, total_records}. "
            "按精确 ID 永久删除一条误记或重复的观察记录（正常离场请用 ashare_log_close 以保留历史与冷静期统计）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Exact record ID to delete from journal/observation_log.json (integer >= 1). 要删除的记录ID。",
                },
            },
            "required": ["id"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Delete Paper-Trading Entry",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
]


def _err_json(message: str) -> str:
    return json.dumps({"ok": False, "error": message}, ensure_ascii=False)


def _as_float(val: Any, label: str) -> float:
    if isinstance(val, bool):
        raise ValueError(f"参数 {label} 必须是数字，不能是布尔值")
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"参数 {label} 必须是有效数字（收到：{val!r}）") from exc
    if not math.isfinite(num):
        raise ValueError(f"参数 {label} 必须是有限数字（收到：{val!r}）")
    return num


def _as_int(val: Any, label: str) -> int:
    if isinstance(val, bool):
        raise ValueError(f"参数 {label} 必须是整数，不能是布尔值")
    if isinstance(val, float) and not val.is_integer():
        raise ValueError(f"参数 {label} 必须是整数（收到：{val!r}）")
    if isinstance(val, str):
        s = val.strip()
        if not s or "." in s:
            raise ValueError(f"参数 {label} 必须是整数（收到：{val!r}）")
        return int(s)
    try:
        return int(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"参数 {label} 必须是整数（收到：{val!r}）") from exc


def _as_bool(val: Any, label: str) -> bool:
    if isinstance(val, bool):
        return val
    raise ValueError(f"参数 {label} 必须是布尔值（true/false）")


def _opt_flag(cli_args: list[str], flag: str, value: Any) -> None:
    """Append `--flag=value` so dash-prefixed strings like `-7%止损` never break argparse."""
    cli_args.append(f"{flag}={value}")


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
        return False, out or err or _err_json(f"CLI exited with code {proc.returncode}")
    except subprocess.TimeoutExpired:
        return False, _err_json(f"CLI timed out after {timeout}s")
    except Exception as exc:
        return False, _err_json(f"CLI execution failed: {exc}")


def dispatch_tool(name: str, args: Any) -> tuple[bool, str]:
    if not isinstance(args, dict):
        return False, _err_json("工具参数 arguments 必须是 JSON 对象")

    try:
        if name == "ashare_profile_get":
            return run_cli(["profile-show"])

        if name == "ashare_profile_set":
            cli_args = ["profile-set"]
            mapping = [
                ("budget", "--budget", lambda v: _as_float(v, "budget")),
                ("slots", "--slots", lambda v: _as_int(v, "slots")),
                ("style", "--style", str),
                ("max_price", "--max-price", lambda v: _as_float(v, "max_price")),
                ("stop_loss_pct", "--stop-loss-pct", lambda v: _as_float(v, "stop_loss_pct")),
                ("trailing_trigger_pct", "--trailing-trigger-pct", lambda v: _as_float(v, "trailing_trigger_pct")),
                ("trailing_drawdown_pct", "--trailing-drawdown-pct", lambda v: _as_float(v, "trailing_drawdown_pct")),
                ("cooldown_days", "--cooldown-days", lambda v: _as_int(v, "cooldown_days")),
                ("max_ma20_dev", "--max-ma20-dev", lambda v: _as_float(v, "max_ma20_dev")),
                ("max_20d_gain", "--max-20d-gain", lambda v: _as_float(v, "max_20d_gain")),
                ("industry_cap", "--industry-cap", lambda v: _as_int(v, "industry_cap")),
                ("exclude_industries", "--exclude-industries", str),
                ("prefer_industries", "--prefer-industries", str),
                ("commission_rate", "--commission-rate", lambda v: _as_float(v, "commission_rate")),
                ("commission_min", "--commission-min", lambda v: _as_float(v, "commission_min")),
            ]
            for key, flag, caster in mapping:
                if args.get(key) is not None:
                    _opt_flag(cli_args, flag, caster(args[key]))
            if args.get("respect_regime") is not None:
                cli_args.append("--respect-regime" if _as_bool(args["respect_regime"], "respect_regime") else "--no-regime")
            return run_cli(cli_args)

        if name == "ashare_market":
            return run_cli(["market"])

        if name == "ashare_scan":
            cli_args = ["scan"]
            mapping = [
                ("top_n", "--top-n", lambda v: _as_int(v, "top_n")),
                ("style", "--style", str),
                ("budget", "--budget", lambda v: _as_float(v, "budget")),
                ("slots", "--slots", lambda v: _as_int(v, "slots")),
                ("max_price", "--max-price", lambda v: _as_float(v, "max_price")),
                ("max_ma20_dev", "--max-ma20-dev", lambda v: _as_float(v, "max_ma20_dev")),
                ("max_buys", "--max-buys", lambda v: _as_int(v, "max_buys")),
                ("max_20d_gain", "--max-20d-gain", lambda v: _as_float(v, "max_20d_gain")),
                ("industry_cap", "--industry-cap", lambda v: _as_int(v, "industry_cap")),
                ("exclude_industries", "--exclude-industries", str),
                ("prefer_industries", "--prefer-industries", str),
            ]
            for key, flag, caster in mapping:
                if args.get(key) is not None:
                    _opt_flag(cli_args, flag, caster(args[key]))
            if args.get("respect_regime") is not None:
                cli_args.append("--respect-regime" if _as_bool(args["respect_regime"], "respect_regime") else "--no-regime")
            return run_cli(cli_args, timeout=300)

        if name == "ashare_diagnose":
            code = str(args.get("code", "")).strip()
            if not code:
                return False, _err_json("缺少必填参数 code（6位A股代码）")
            cli_args = ["diagnose"]
            if args.get("news_days") is not None:
                _opt_flag(cli_args, "--news-days", _as_int(args["news_days"], "news_days"))
            cli_args += ["--", code]
            return run_cli(cli_args)

        if name == "ashare_log_add":
            code = str(args.get("code", "")).strip()
            stock_name = str(args.get("name", "")).strip()
            if not code or not stock_name:
                return False, _err_json("缺少必填参数 code 或 name")
            cli_args = ["log-add"]
            if args.get("price") is not None:
                _opt_flag(cli_args, "--price", _as_float(args["price"], "price"))
            if args.get("lots") is not None:
                lots_val = _as_int(args["lots"], "lots")
                if lots_val < 1:
                    return False, _err_json("参数 lots 必须为 >= 1 的整数")
                _opt_flag(cli_args, "--lots", lots_val)
            if args.get("stop_loss") is not None:
                _opt_flag(cli_args, "--stop-loss", _as_float(args["stop_loss"], "stop_loss"))
            if args.get("target_price") is not None:
                _opt_flag(cli_args, "--target-price", _as_float(args["target_price"], "target_price"))
            if args.get("reason") is not None:
                _opt_flag(cli_args, "--reason", str(args["reason"]))
            cli_args += ["--", code, stock_name]
            return run_cli(cli_args)

        if name == "ashare_log_update":
            if args.get("id") is None and not str(args.get("code") or "").strip():
                return False, _err_json("请至少提供 id 或 code 参数之一")
            cli_args = ["log-update"]
            if args.get("id") is not None:
                _opt_flag(cli_args, "--id", _as_int(args["id"], "id"))
            if args.get("code") is not None:
                _opt_flag(cli_args, "--code", str(args["code"]))
            if args.get("price") is not None:
                _opt_flag(cli_args, "--price", _as_float(args["price"], "price"))
            if args.get("lots") is not None:
                _opt_flag(cli_args, "--lots", _as_int(args["lots"], "lots"))
            if args.get("stop_loss") is not None:
                _opt_flag(cli_args, "--stop-loss", _as_float(args["stop_loss"], "stop_loss"))
            if args.get("target_price") is not None:
                _opt_flag(cli_args, "--target-price", _as_float(args["target_price"], "target_price"))
            if args.get("reason") is not None:
                _opt_flag(cli_args, "--reason", str(args["reason"]))
            return run_cli(cli_args)

        if name == "ashare_log_review":
            return run_cli(["log-review"])

        if name == "ashare_log_close":
            if args.get("id") is None and not str(args.get("code") or "").strip():
                return False, _err_json("请至少提供 id 或 code 参数之一")
            cli_args = ["log-close"]
            if args.get("id") is not None:
                _opt_flag(cli_args, "--id", _as_int(args["id"], "id"))
            if args.get("code") is not None:
                _opt_flag(cli_args, "--code", str(args["code"]))
            if args.get("price") is not None:
                _opt_flag(cli_args, "--price", _as_float(args["price"], "price"))
            if args.get("note") is not None:
                _opt_flag(cli_args, "--note", str(args["note"]))
            return run_cli(cli_args)

        if name == "ashare_log_delete":
            if args.get("id") is None:
                return False, _err_json("缺少必填参数 id")
            return run_cli(["log-delete", f"--id={_as_int(args['id'], 'id')}"])

        return False, _err_json(f"未知工具: {name}")
    except ValueError as exc:
        return False, _err_json(str(exc))
    except Exception as exc:
        return False, _err_json(f"工具执行异常: {exc}")


def send_response(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle_message(msg: dict[str, Any]) -> None:
    if "id" not in msg:
        return
    msg_id = msg.get("id")
    method = msg.get("method")

    try:
        if method == "initialize":
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            proto = params.get("protocolVersion") or "2024-11-05"
            send_response({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": proto,
                    "capabilities": {"tools": {}},
                    "serverInfo": {
                        "name": "a-share-assistant",
                        "version": "3.6.0",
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
            params = msg.get("params")
            if not isinstance(params, dict):
                send_response({
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": "Invalid params: expected object"},
                })
                return
            tool_name = params.get("name", "")
            tool_args = params.get("arguments")
            if tool_args is None:
                tool_args = {}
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
    except Exception as exc:
        send_response({
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {
                "code": -32603,
                "message": f"Internal error: {exc}",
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
            send_response({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            })
            continue
        if isinstance(msg, dict):
            handle_message(msg)


if __name__ == "__main__":
    main()
