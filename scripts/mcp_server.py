#!/usr/bin/env python3
"""
Standard MCP (Model Context Protocol) stdio server for A-Share Assistant v3.5.
Zero third-party dependencies (uses Python stdlib only).
Exposes 8 tools including personalized strategy profile management (`ashare_profile_get` / `ashare_profile_set`).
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

TOOLS: list[dict[str, Any]] = [
    {
        "name": "ashare_profile_get",
        "description": "读取当前用户的专属策略档案（config/user_profile.json）。若 configured=false，请先按返回的 onboarding_questions 询问用户并调用 ashare_profile_set 保存专属策略。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_profile_set",
        "description": "保存用户的专属策略档案（可用资金、分仓数、6种风险风格之一、股价上限、止损止盈、行业排除/偏好、券商佣金等）。后续 market/scan/log-* 自动按此档案运行。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "budget": {"type": "number", "description": "可用总资金（人民币）"},
                "slots": {"type": "integer", "description": "期望分仓数（省略则按资金自动建议）"},
                "style": {
                    "type": "string",
                    "enum": STYLE_ENUM,
                    "description": "策略风格：conservative保守低波 / balanced稳健趋势 / oversold超跌低吸 / momentum波段动量 / rotation强势轮动 / leader激进龙头",
                },
                "max_price": {"type": "number", "description": "单股最高股价上限（元）"},
                "stop_loss_pct": {"type": "number", "description": "硬止损百分比（如 5 / 7 / 8）"},
                "trailing_trigger_pct": {"type": "number", "description": "移动止盈触发浮盈百分比"},
                "trailing_drawdown_pct": {"type": "number", "description": "移动止盈从高点回撤百分比"},
                "cooldown_days": {"type": "integer", "description": "止损后冷静期交易日数"},
                "max_ma20_dev": {"type": "number", "description": "偏离 MA20 防追高上限百分比"},
                "max_20d_gain": {"type": "number", "description": "近 20 日涨幅预警上限百分比"},
                "industry_cap": {"type": "integer", "description": "同行业最多入选只数"},
                "exclude_industries": {"type": "string", "description": "排除行业，逗号分隔（如 银行,地产）"},
                "prefer_industries": {"type": "string", "description": "偏好行业，逗号分隔（如 电子,医药）"},
                "commission_rate": {"type": "number", "description": "单边佣金率（如 0.00025）"},
                "commission_min": {"type": "number", "description": "单边最低佣金（免五填 0）"},
                "respect_regime": {"type": "boolean", "description": "是否按沪深300红黄绿灯动态控仓"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_market",
        "description": "获取今日 A 股沪深300 三档红黄绿灯（按用户自己的仓位与风格动态计算）、四大指数实时快照与热门板块。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_scan",
        "description": "按用户专属策略档案扫描主板高流动性股票（所有参数均可留空继承个人档案，或临时传参覆盖）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "top_n": {"type": "integer", "description": "初筛主板流动性前 N 只（默认 350）", "default": 350},
                "style": {"type": "string", "enum": STYLE_ENUM, "description": "临时覆盖策略风格"},
                "budget": {"type": "number", "description": "临时覆盖总预算（人民币）"},
                "slots": {"type": "integer", "description": "临时覆盖基础分仓数"},
                "max_price": {"type": "number", "description": "临时覆盖单股最高股价"},
                "max_ma20_dev": {"type": "number", "description": "临时覆盖偏离 MA20 上限百分比"},
                "max_buys": {"type": "integer", "description": "严格买点池最多返回只数（默认 5）", "default": 5},
                "max_20d_gain": {"type": "number", "description": "临时覆盖近 20 日防追高涨幅阈值"},
                "industry_cap": {"type": "integer", "description": "临时覆盖同行业最多入选只数"},
                "exclude_industries": {"type": "string", "description": "临时覆盖排除行业（逗号分隔）"},
                "prefer_industries": {"type": "string", "description": "临时覆盖偏好行业（逗号分隔）"},
                "respect_regime": {"type": "boolean", "description": "是否按沪深300红黄绿灯自动收紧仓位"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_diagnose",
        "description": "单只 A 股全面诊断：最新价、近 4 期核心财报与财务红灯、近 10 日技术指标、近期公告、未来 90 天解禁计划与近 90 天股东增减持。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "6 位 A 股代码，例如 000001 或 600519"},
                "news_days": {"type": "integer", "description": "查询最近多少天的公告/新闻（默认 14）", "default": 14},
            },
            "required": ["code"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_log_add",
        "description": "将一只股票加入本地模拟观察账本（止损比例与冷静期自动按用户策略档案计算）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "6 位 A 股代码"},
                "name": {"type": "string", "description": "股票名称"},
                "price": {"type": "number", "description": "买入/观察参考价（可选，留空自动抓最新价）"},
                "lots": {"type": "integer", "description": "手数（默认 1）", "default": 1},
                "stop_loss": {"type": "number", "description": "参考止损价（可选，默认按个人档案止损%）"},
                "target_price": {"type": "number", "description": "目标止盈价（可选）"},
                "reason": {"type": "string", "description": "加入观察池的简短理由", "default": ""},
            },
            "required": ["code", "name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_log_review",
        "description": "复盘本地模拟观察账本，按用户专属手续费、止损止盈与策略离场信号核算毛收益与扣费净收益。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_log_close",
        "description": "按 id 或代码结清/平仓本地模拟观察账本中的一条记录。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "观察记录 ID（与 code 二选一）"},
                "code": {"type": "string", "description": "6 位 A 股代码（与 id 二选一）"},
                "price": {"type": "number", "description": "平仓价（可选，留空自动抓最新价）"},
                "note": {"type": "string", "description": "离场原因备注", "default": ""},
            },
            "additionalProperties": False,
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
                    "version": "3.5.2",
                },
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
