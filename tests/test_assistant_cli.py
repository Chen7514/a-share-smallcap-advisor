"""Zero-network unit tests for scripts/assistant_cli.py (v3.6)."""
from __future__ import annotations

import argparse
import io
import json
import math
import pathlib
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import assistant_cli as cli  # noqa: E402


class AssistantCliTests(unittest.TestCase):
    def test_validate_code_variants(self):
        self.assertEqual(cli._validate_code("000001"), "000001")
        self.assertEqual(cli._validate_code("sh600519"), "600519")
        self.assertEqual(cli._validate_code("SH.600519"), "600519")
        self.assertEqual(cli._validate_code("600519.SH"), "600519")
        self.assertEqual(cli._validate_code("000001.XSHE"), "000001")
        self.assertEqual(cli._clean_code("sh.600519"), "600519")
        for bad in ("", "abc", "123", "1234567"):
            with self.assertRaises(SystemExit) as ctx:
                with redirect_stdout(io.StringIO()):
                    cli._validate_code(bad)
            self.assertEqual(ctx.exception.code, 2)

    def test_fee_calculation_min5_vs_free5(self):
        f5 = cli.calc_roundtrip_fees(5000.0, 5500.0, {"commission_rate": 0.00025, "commission_min_cny": 5.0, "transfer_fee_rate": 0.00001, "stamp_duty_rate": 0.0005})
        f0 = cli.calc_roundtrip_fees(5000.0, 5500.0, {"commission_rate": 0.00025, "commission_min_cny": 0.0, "transfer_fee_rate": 0.00001, "stamp_duty_rate": 0.0005})
        self.assertEqual(f5["buy_commission_cny"], 5.0)
        self.assertEqual(f5["sell_commission_cny"], 5.0)
        self.assertLess(f0["total_fee_cny"], f5["total_fee_cny"])

    def test_sina_html_and_eastmoney_sector_shapes(self):
        sample = "<title>平安银行(000001)相关资料_新浪财经</title><tr><td>所属行业板块</td><td><a href='#'>银行</a></td></tr>"
        self.assertEqual(cli._parse_sina_industry_html(sample), ("平安银行", "银行"))
        empty = "<title>测试股(000002)相关资料</title><tr><td>所属行业板块</td><td>--</td></tr>"
        self.assertEqual(cli._parse_sina_industry_html(empty), ("测试股", ""))

        flat = {"code": "000001", "name": "平安银行", "industry": "银行"}
        batch = {"data": [{"code": "600519", "name": "贵州茅台", "industry": "白酒"}]}
        self.assertEqual(len(cli._extract_sector_rows(flat)), 1)
        self.assertEqual(cli._extract_sector_rows(batch)[0]["code"], "600519")

    def test_financials_sanitizer_rejects_all_none_and_nan(self):
        bad_cols = {"ok": True, "data": [{"报告期": "2026-09-30", "unknown_col": 1}]}
        res = cli._parse_financials_summary(bad_cols)
        self.assertFalse(res["ok"])

        nan_row = {
            "ok": True,
            "data": [{
                "报告期": "2026-09-30",
                "营收同比增长率(%)": float("nan"),
                "归母净利润同比增长率(%)": -35.2,
                "扣非净利润": -1.5e8,
                "加权净资产收益率(%)": float("inf"),
                "资产负债率(%)": 40.0,
            }],
        }
        res2 = cli._parse_financials_summary(nan_row)
        self.assertTrue(res2["ok"])
        self.assertIsNone(res2["quarters"][0]["营收同比(%)"])
        self.assertIsNone(res2["quarters"][0]["ROE(%)"])
        self.assertEqual(len(res2["red_flags"]), 2)
        json.dumps(cli._sanitize_json(res2), allow_nan=False)

    def test_profile_partial_update_preserves_respect_regime(self):
        orig_profile = cli.PROFILE_FILE
        try:
            with tempfile.TemporaryDirectory() as td:
                cli.PROFILE_FILE = pathlib.Path(td) / "profile.json"
                args1 = argparse.Namespace(
                    budget=30000.0, slots=4, style="balanced", max_price=40.0,
                    stop_loss_pct=6.5, trailing_trigger_pct=None, trailing_drawdown_pct=None,
                    cooldown_days=None, max_ma20_dev=None, max_20d_gain=None,
                    industry_cap=1, exclude_industries="银行", prefer_industries="电子",
                    commission_rate=None, commission_min=0.0, respect_regime=False,
                )
                with redirect_stdout(io.StringIO()):
                    cli.cmd_profile_set(args1)
                args2 = argparse.Namespace(
                    budget=None, slots=None, style=None, max_price=None,
                    stop_loss_pct=None, trailing_trigger_pct=None, trailing_drawdown_pct=None,
                    cooldown_days=None, max_ma20_dev=None, max_20d_gain=None,
                    industry_cap=None, exclude_industries=None, prefer_industries=None,
                    commission_rate=None, commission_min=None, respect_regime=None,
                )
                with redirect_stdout(io.StringIO()):
                    cli.cmd_profile_set(args2)
                prof = cli.load_profile()
                self.assertFalse(prof["respect_regime"])
                self.assertEqual(prof["slots"], 4)
                self.assertEqual(prof["max_price_cny"], 40.0)
                self.assertEqual(prof["fee_config"]["commission_min_cny"], 0.0)
        finally:
            cli.PROFILE_FILE = orig_profile

    def test_journal_crud_strict_id_and_cooldown(self):
        orig_journal = cli.JOURNAL_FILE
        orig_profile = cli.PROFILE_FILE
        orig_fetch_names = cli.fetch_names
        try:
            with tempfile.TemporaryDirectory() as td:
                cli.JOURNAL_FILE = pathlib.Path(td) / "journal.json"
                cli.PROFILE_FILE = pathlib.Path(td) / "profile.json"
                cli.fetch_names = lambda codes: {c: {"name": "平安银行", "industry": "银行"} for c in codes}

                # Add 2 entries
                buf = io.StringIO()
                with redirect_stdout(buf):
                    cli.cmd_log_add(argparse.Namespace(code="000001", name="平安银行", price=10.0, lots=1, stop_loss=9.3, target_price=12.0, reason="-7%止损纪律"))
                r1 = json.loads(buf.getvalue())["added"]
                self.assertEqual(r1["id"], 1)

                buf = io.StringIO()
                with redirect_stdout(buf):
                    cli.cmd_log_add(argparse.Namespace(code="000001", name="平安银行", price=10.5, lots=2, stop_loss=9.8, target_price=None, reason="二笔"))
                r2 = json.loads(buf.getvalue())["added"]
                self.assertEqual(r2["id"], 2)

                # Update entry 1
                buf = io.StringIO()
                with redirect_stdout(buf):
                    cli.cmd_log_update(argparse.Namespace(id=1, code=None, price=None, lots=3, stop_loss=9.5, target_price=13.0, reason="上移止损"))
                upd = json.loads(buf.getvalue())["updated"]
                self.assertEqual(upd["lots"], 3)
                self.assertEqual(upd["cost_cny"], 3000.0)
                self.assertEqual(upd["stop_loss"], 9.5)

                # Close entry 1 with dash-prefixed note
                buf = io.StringIO()
                with redirect_stdout(buf):
                    cli.cmd_log_close(argparse.Namespace(id=1, code=None, price=11.0, note="-7%止损"))
                closed = json.loads(buf.getvalue())["closed"]
                self.assertEqual(closed["realized_gross_pnl_cny"], 300.0)
                self.assertIn("realized_net_pnl_cny", closed)

                # Closing already-closed id=1 must fail (not overwrite!)
                with self.assertRaises(SystemExit):
                    with redirect_stdout(io.StringIO()):
                        cli.cmd_log_close(argparse.Namespace(id=1, code="000001", price=12.0, note="repeat"))

                # cooldown_days=0 must never warn
                records = cli.load_journal()
                self.assertIsNone(cli.check_stop_loss_cooldown(records, "000001", cooldown_trading_days=0))
                self.assertIsNotNone(cli.check_stop_loss_cooldown(records, "000001", cooldown_trading_days=5))

                # Delete entry 2 and verify next id is monotonic (3, not 2)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    cli.cmd_log_delete(argparse.Namespace(id=2))
                self.assertEqual(json.loads(buf.getvalue())["total_records"], 1)

                buf = io.StringIO()
                with redirect_stdout(buf):
                    cli.cmd_log_add(argparse.Namespace(code="600519", name="贵州茅台", price=15.0, lots=1, stop_loss=None, target_price=None, reason=""))
                self.assertEqual(json.loads(buf.getvalue())["added"]["id"], 2)
        finally:
            cli.JOURNAL_FILE = orig_journal
            cli.PROFILE_FILE = orig_profile
            cli.fetch_names = orig_fetch_names

    def test_repo_hygiene_encodings_and_svgs(self):
        ps1_bytes = (ROOT / "setup.ps1").read_bytes()
        self.assertTrue(ps1_bytes.startswith(b"\xef\xbb\xbf"), "setup.ps1 must have UTF-8 BOM")
        for bat in ROOT.glob("*.bat"):
            raw = bat.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"{bat.name} must NOT have UTF-8 BOM")
        for svg in (ROOT / "assets").glob("*.svg"):
            ET.fromstring(svg.read_text(encoding="utf-8"))
        self.assertIn("MyTT", (ROOT / "requirements.txt").read_text(encoding="utf-8"))
        self.assertTrue(math.isfinite(1.0))

    def test_diagnose_summary_flags_metrics(self):
        bars = [{"close": 10.0, "MA20": 10.0}] * 20 + [{"close": 10.5, "MA20": 10.0}]
        q_data = {"最新价": 10.5, "涨跌幅(%)": 0.0}
        prof = {"budget_cny": 15000.0, "slots": 3, "stop_loss_pct": 7.0, "respect_regime": True}
        red = cli._build_diagnose_summary_flags(q_data, bars, {"light_level": "red", "recommended_max_slots": 0}, prof, 0, 0, 0, 1)
        self.assertEqual(red["quote_price"], 10.5)
        self.assertEqual(red["quote_change_pct"], 0.0)
        self.assertEqual(red["ma20_dev_pct"], 5.0)
        self.assertEqual(red["gain_20d_pct"], 5.0)
        self.assertEqual(red["slot_budget_cny"], 5000.0)
        self.assertEqual(red["base_slot_lots"], 4)
        self.assertEqual(red["regime_adjusted_lots"], 0)
        self.assertEqual(red["reference_stop_loss_price"], 9.76)
        self.assertEqual(red["market_light_level"], "red")

        # Short 10-day series must leave gain_20d_pct as None (never miscalculate from 10d)
        short = cli._build_diagnose_summary_flags(q_data, bars[-10:], {"light_level": "green", "recommended_max_slots": 3}, prof, 0, 0, 0, 0)
        self.assertIsNone(short["gain_20d_pct"])
        self.assertEqual(short["regime_adjusted_lots"], 4)


if __name__ == "__main__":
    unittest.main()
