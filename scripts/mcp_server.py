#!/usr/bin/env python3
"""
Standard MCP (Model Context Protocol) stdio server for A-Share Assistant v3.4.
Zero third-party dependencies (uses Python stdlib only).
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

TOOLS: list[dict[str, Any]] = [
    {
        "name": "ashare_market",
        "description": "获取今日 A 股沪深300 三档红黄绿灯（绿灯最多3仓/黄灯最多1仓/红灯0仓）、四大指数实时快照与热门板块。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_scan",
        "description": "按小资金稳健趋势策略扫描主板高流动性股票，自动应用三档红黄绿灯、同行业限1只、防追高(MA20偏离<=8%)，输出严格买点池/降级观察池/临近买点池。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "top_n": {"type": "integer", "description": "初筛主板流动性前 N 只（默认 350）", "default": 350},
                "budget": {"type": "number", "description": "总预算（人民币，默认 15000）", "default": 15000},
                "slots": {"type": "integer", "description": "基础分仓数（默认 3）", "default": 3},
                "max_price": {"type": "number", "description": "单股最高股价（默认 50 元）", "default": 50},
                "max_ma20_dev": {"type": "number", "description": "严格买点允许偏离 MA20 的最大百分比（默认 8.0）", "default": 8.0},
                "max_buys": {"type": "integer", "description": "严格买点池最多返回只数（默认 5）", "default": 5},
                "max_20d_gain": {"type": "number", "description": "近 20 日防追高涨幅阈值（默认 40.0）", "default": 40.0},
                "respect_regime": {"type": "boolean", "description": "是否按沪深300红黄绿灯自动收紧仓位（默认 true）", "default": True},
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
        "description": "将一只股票加入本地模拟观察账本（未填止损价时默认按买入价 -7% 设置，并自动检查 5 个交易日止损冷静期）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "6 位 A 股代码"},
                "name": {"type": "string", "description": "股票名称"},
                "price": {"type": "number", "description": "买入/观察参考价（可选，留空自动抓最新价）"},
                "lots": {"type": "integer", "description": "手数（默认 1）", "default": 1},
                "stop_loss": {"type": "number", "description": "参考止损价（可选，默认 -7%）"},
                "target_price": {"type": "number", "description": "目标止盈价（可选）"},
                "reason": {"type": "string", "description": "加入观察池的简短理由", "default": ""},
            },
            "required": ["code", "name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ashare_log_review",
        "description": "复盘本地模拟观察账本，计算毛收益与扣费后净收益，并按优先级给出 -7% 硬止损、移动止盈与策略离场信号。",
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
    if name == "ashare_market":
        return run_cli(["market"])

    if name == "ashare_scan":
        cli_args = ["scan"]
        if args.get("top_n") is not None:
            cli_args += ["--top-n", str(int(args["top_n"]))]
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

    # Notifications have no id; silently ignore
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
                    "version": "3.4.0",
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
