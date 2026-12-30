"""Zero-network unit tests for scripts/mcp_server.py and scripts/prompt_exporter.py (v3.6)."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import mcp_server as mcp  # noqa: E402
import prompt_exporter as pe  # noqa: E402


class McpAndExporterTests(unittest.TestCase):
    def test_mcp_stdio_10_tools_and_malformed_inputs(self):
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "prompts/list"},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "ashare_profile_get", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "ashare_log_close", "arguments": {}}},
            # Malformed LLM arguments MUST NOT crash the stdio server
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "ashare_profile_set", "arguments": {"budget": "15000元"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "ashare_log_add", "arguments": {"code": "000001", "name": "平安银行", "lots": True}}},
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "ashare_log_delete", "arguments": {"id": "1.5"}}},
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "ashare_profile_get", "arguments": "bad"}},
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "ashare_log_review", "arguments": {}}},
        ]
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "mcp_server.py")],
            input="\n".join(json.dumps(r) for r in reqs) + "\n",
            text=True,
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
        lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 11)
        init = lines[0]["result"]
        self.assertEqual(init["serverInfo"]["version"], "3.6.0")
        self.assertTrue(init.get("instructions"))
        tools = lines[1]["result"]["tools"]
        self.assertEqual(len(tools), 10)
        names = {t["name"] for t in tools}
        self.assertIn("ashare_log_update", names)
        self.assertIn("ashare_log_delete", names)
        self.assertTrue(all(isinstance(t.get("annotations", {}).get("readOnlyHint"), bool) for t in tools))
        self.assertFalse(lines[4]["result"]["isError"])
        for err_idx in (5, 6, 7, 8, 9):
            self.assertTrue(lines[err_idx]["result"]["isError"])
        self.assertFalse(lines[10]["result"]["isError"])

    def test_mcp_dash_flag_helper(self):
        args: list[str] = []
        mcp._opt_flag(args, "--note", "-7%止损")
        self.assertEqual(args, ["--note=-7%止损"])

    def test_prompt_exporter_flags_and_parsers(self):
        parser = pe.build_parser()
        for argv in (
            ["--no-clipboard", "market"],
            ["market", "--no-clipboard"],
            ["--no-clipboard", "scan", "--style", "leader", "--max-buys", "3", "--no-regime"],
            ["scan", "--no-clipboard"],
            ["--no-clipboard", "diagnose", "000001"],
            ["diagnose", "000001", "--no-clipboard"],
            ["--no-clipboard", "log-review"],
            ["log-review", "--no-clipboard"],
        ):
            ns = parser.parse_args(argv)
            self.assertTrue(ns.no_clipboard_root or getattr(ns, "no_clipboard_sub", False))

        self.assertEqual(pe._parse_float("5万", 15000.0, "预算", min_val=1000.0), 50000.0)
        self.assertEqual(pe._parse_float("nan", 15000.0, "预算", min_val=1000.0), 15000.0)
        self.assertEqual(pe._parse_float("inf", 15000.0, "预算", min_val=1000.0), 15000.0)
        self.assertEqual(pe._parse_int("999", 3, "仓位", min_val=1, max_val=20), 3)

    def test_prompt_exporter_compact_json_and_unconfigured_notice(self):
        pretty = json.dumps({"name": "平安银行", "nested": {"a": 1, "b": 2}}, ensure_ascii=False, indent=2)
        orig_loader = pe.load_active_profile
        try:
            pe.load_active_profile = lambda: {"configured": False}
            prompt = pe.build_prompt("测试", pretty)
            self.assertIn("configured=false", prompt)
            self.assertIn("临时默认参考参数", prompt)
            self.assertIn('{"name":"平安银行","nested":{"a":1,"b":2}}', prompt)

            pe.load_active_profile = lambda: {"configured": True, "budget_cny": 30000, "slots": 4}
            summary = pe._build_rules_summary()
            self.assertIn("我的专属策略档案", summary)
            self.assertNotIn("configured=false", summary)
            self.assertIn("严禁用个股均线代替大盘红黄绿灯", summary)
            self.assertIn("严禁用 10 日窗口数据硬算近 20 日涨幅", summary)
        finally:
            pe.load_active_profile = orig_loader

    def test_prompt_exporter_task_specific_templates(self):
        market_t = pe._build_output_instructions("market")
        self.assertIn("hot_sectors_stale=true", market_t)
        self.assertIn("四大指数", market_t)

        scan_t = pe._build_output_instructions("scan")
        self.assertIn("strict_buy_candidates", scan_t)
        self.assertIn("near_signal_watchlist", scan_t)
        self.assertIn("suggested_lots", scan_t)
        self.assertIn("default_stop_loss", scan_t)
        self.assertIn("diagnose <6位代码>", scan_t)
        self.assertNotIn("summary_flags", scan_t)

        diag_t = pe._build_output_instructions("diagnose")
        self.assertIn("summary_flags", diag_t)
        self.assertIn("严禁用个股均线代替大盘红黄绿灯", diag_t)
        self.assertIn("严禁用 10 日窗口数据硬算近 20 日涨幅", diag_t)

        rev_t = pe._build_output_instructions("log_review")
        self.assertIn("账本总体复盘", rev_t)
        self.assertIn("硬止损 > 移动止盈", rev_t)


if __name__ == "__main__":
    unittest.main()
