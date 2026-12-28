#!/usr/bin/env python3
"""
A-Share Assistant Unified CLI (v3.4 - 3-Tier HS300 Light + 3-Slot/50CNY + 5d Stop-Loss Cooldown)
Features:
- 3-Tier Market Regime Light (HS300 vs MA20/MA60 & MA20 slope): Green=3 slots (~5,000 CNY), Yellow=1 slot, Red=0 slots
- Wider Mainboard Scan (default top 350 liquid stocks, max-price 50 CNY) + Industry Concentration Cap (max 1 per sector)
- Anti-Chasing Cap: strict_buy_candidates capped at MA20 deviation <= 8%; higher deviation demoted to pullback watch
- Near-Signal Watchlist (top 5 healthy uptrend stocks near MA20 support 0%-4.5%, RSI 40-65, no chasing)
- Fundamental Financial Audit in `diagnose`: latest 4 quarters revenue/profit/ROE/debt + automatic red-flag alerts
- Decisive Exit, T+1 & 5-Day Stop-Loss Cooldown + Realistic Fee Deduction in `log-add` / `log-review`
"""
import argparse
import json
import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PYTHON_EXE = Path(sys.executable)
DATA_DIR = BASE_DIR / "repos" / "a-share-skill" / "a-share-data"
STRATEGY_DIR = BASE_DIR / "repos" / "a-share-skill" / "a-share-strategy-mainboard-multi-swing-defensive"
STRATEGY_SCRIPTS = STRATEGY_DIR / "scripts"
JOURNAL_FILE = BASE_DIR / "journal" / "observation_log.json"

# Default A-share fee rates for small-capital realism (set commission_min_cny=0 if 免五 is enabled later)
FEE_CONFIG = {
    "commission_rate": 0.00025,    # 万2.5 each side
    "commission_min_cny": 5.0,     # 单边最低5元 (免五账户可调为0)
    "transfer_fee_rate": 0.00001,  # 过户费 万0.1 each side
    "stamp_duty_rate": 0.0005,     # 印花税 千0.5 sell side only
}


def calc_roundtrip_fees(buy_amount: float, sell_amount: float) -> dict:
    """Estimate A-share round-trip trading fees for a single buy+sell position."""
    buy_comm = max(FEE_CONFIG["commission_min_cny"], buy_amount * FEE_CONFIG["commission_rate"])
    sell_comm = max(FEE_CONFIG["commission_min_cny"], sell_amount * FEE_CONFIG["commission_rate"])
    buy_transfer = buy_amount * FEE_CONFIG["transfer_fee_rate"]
    sell_transfer = sell_amount * FEE_CONFIG["transfer_fee_rate"]
    sell_stamp = sell_amount * FEE_CONFIG["stamp_duty_rate"]
    total_fee = buy_comm + sell_comm + buy_transfer + sell_transfer + sell_stamp
    return {
        "buy_commission_cny": round(buy_comm, 2),
        "sell_commission_cny": round(sell_comm, 2),
        "transfer_fee_cny": round(buy_transfer + sell_transfer, 2),
        "stamp_duty_cny": round(sell_stamp, 2),
        "total_fee_cny": round(total_fee, 2),
        "fee_note": "默认万2.5佣金(单边最低5元，免五可调为0)+双边过户费万0.1+卖出印花税千0.5",
    }

sys.path.insert(0, str(STRATEGY_SCRIPTS))


def run_py(script_path: Path, args: list[str], cwd: Path, timeout: int = 120) -> dict:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [str(PYTHON_EXE), str(script_path)] + args
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        out = proc.stdout.strip()
        if proc.returncode != 0:
            err_text = proc.stderr.strip() or out or f"exit {proc.returncode}"
            if "API 9201" in err_text or "返回数据为空" in err_text:
                return {"ok": True, "status": "empty", "data": []}
            return {"ok": False, "error": err_text}
        try:
            return {"ok": True, "data": json.loads(out)}
        except json.JSONDecodeError:
            return {"ok": True, "raw": out}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"timeout after {timeout}s"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def fetch_names(codes: list[str]) -> dict[str, dict]:
    if not codes:
        return {}
    res = run_py(DATA_DIR / "scripts" / "fetch_sector_info.py", codes + ["--no-concepts", "--json"], DATA_DIR, 45)
    out = {}
    if res.get("ok") and isinstance(res.get("data"), dict):
        for row in res["data"].get("data", []):
            c = str(row.get("code", "")).zfill(6)
            if row.get("name") or row.get("industry"):
                out[c] = {"name": row.get("name") or "", "industry": row.get("industry") or ""}

    missing = [c for c in codes if not out.get(c, {}).get("name")]
    if missing:
        try:
            cache_file = BASE_DIR / "cache" / "a_code_name.json"
            code_map = None
            if cache_file.exists():
                age_sec = datetime.now().timestamp() - cache_file.stat().st_mtime
                if age_sec < 7 * 86400:
                    code_map = json.loads(cache_file.read_text(encoding="utf-8"))
            if not code_map:
                import akshare as ak
                df = ak.stock_info_a_code_name()
                code_map = {str(r["code"]).zfill(6): str(r["name"]) for _, r in df.iterrows()}
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(code_map, ensure_ascii=False), encoding="utf-8")
            for c in missing:
                if c in code_map:
                    out.setdefault(c, {"name": "", "industry": ""})
                    out[c]["name"] = code_map[c]
        except Exception:
            pass
    return out


def get_market_regime() -> dict:
    """3-tier HS300 market regime light:
    - Green: close >= MA20 -> normal up to 3 slots (~5,000 CNY/slot)
    - Yellow: close < MA20, still >= MA60 and MA20 not rolling down -> defensive max 1 slot
    - Red: close < MA20 AND (< MA60 OR MA20 sloping downward) -> 0 slots (空仓休息只看不动)
    """
    try:
        from paper_trading.market_data import MarketDataProvider

        provider = MarketDataProvider()
        df = provider.get_history("sh000300", count=80)
        if df is not None and len(df) >= 25:
            closes = df["close"].astype(float)
            close = float(closes.iloc[-1])
            ma20 = float(closes.tail(20).mean())
            ma20_prev5 = float(closes.iloc[-25:-5].mean())
            ma60 = float(closes.tail(60).mean()) if len(closes) >= 60 else ma20
            ma20_slope_5d_pct = round((ma20 / ma20_prev5 - 1.0) * 100.0, 2) if ma20_prev5 else 0.0
            above_ma20 = close >= ma20
            above_ma60 = close >= ma60
            ma20_falling = ma20 < ma20_prev5

            if above_ma20:
                light_level = "green"
                light = "绿灯(趋势偏多，正常最多3仓)"
                max_slots = 3
            elif (not above_ma60) or ma20_falling:
                light_level = "red"
                reasons = []
                if not above_ma60:
                    reasons.append("跌破60日线")
                if ma20_falling:
                    reasons.append(f"MA20近5日下行({ma20_slope_5d_pct:+.2f}%)")
                light = f"红灯(跌破20日线且{'/'.join(reasons)}，空仓休息只看不动)"
                max_slots = 0
            else:
                light_level = "yellow"
                light = "黄灯(跌破20日线但守住60日线且MA20未走坏，防守最多1仓)"
                max_slots = 1

            return {
                "index": "沪深300(sh000300)",
                "close": round(close, 2),
                "ma20": round(ma20, 2),
                "ma60": round(ma60, 2),
                "ma20_prev5": round(ma20_prev5, 2),
                "ma20_slope_5d_pct": ma20_slope_5d_pct,
                "above_ma20": above_ma20,
                "above_ma60": above_ma60,
                "ma20_falling": ma20_falling,
                "light_level": light_level,
                "light": light,
                "recommended_max_slots": max_slots,
            }
    except Exception as e:
        return {"light_level": "unknown", "light": "未知(默认按稳健1-3仓)", "recommended_max_slots": 3, "error": str(e)}
    return {"light_level": "unknown", "light": "未知(默认按稳健1-3仓)", "recommended_max_slots": 3}


def cmd_market(_args):
    indices = run_py(
        DATA_DIR / "scripts" / "fetch_realtime.py",
        ["--multi-quote", "sh000001,sz399001,sz399006,sh000300", "--json"],
        DATA_DIR,
        45,
    )
    hot_sectors = run_py(
        DATA_DIR / "scripts" / "fetch_danginvest.py",
        ["--summary", "--mode", "sub", "--limit", "10", "--json"],
        DATA_DIR,
        45,
    )
    res = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "market_regime": get_market_regime(),
        "indices": indices,
        "hot_sectors": hot_sectors,
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_diagnose(args):
    code = str(args.code).strip().zfill(6)
    today = datetime.now().strftime("%Y-%m-%d")
    end_90d = (datetime.now() + timedelta(days=90)).strftime("%Y-%m-%d")
    start_90d = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")

    tech = run_py(DATA_DIR / "scripts" / "fetch_technical.py", [code, "--json"], DATA_DIR, 45)
    if tech.get("ok") and isinstance(tech.get("data"), list) and len(tech["data"]) > 10:
        tech["data"] = tech["data"][-10:]

    fin_raw = run_py(DATA_DIR / "scripts" / "fetch_history.py", ["--financials", code, "--json"], DATA_DIR, 45)
    fin_summary = {"ok": False, "quarters": [], "red_flags": []}
    if fin_raw.get("ok") and isinstance(fin_raw.get("data"), list) and fin_raw["data"]:
        top4 = []
        for q in fin_raw["data"][:4]:
            top4.append({
                "报告期": str(q.get("报告期", ""))[:10],
                "公告日期": str(q.get("公告日期", ""))[:10],
                "营收同比(%)": round(q["营收同比增长率(%)"], 2) if q.get("营收同比增长率(%)") is not None else None,
                "归母净利同比(%)": round(q["归母净利润同比增长率(%)"], 2) if q.get("归母净利润同比增长率(%)") is not None else None,
                "扣非净利(亿元)": round(q["扣非净利润"] / 1e8, 2) if q.get("扣非净利润") is not None else None,
                "ROE(%)": q.get("加权净资产收益率(%)"),
                "资产负债率(%)": round(q["资产负债率(%)"], 2) if q.get("资产负债率(%)") is not None else None,
            })
        flags = []
        latest = top4[0]
        if latest.get("扣非净利(亿元)") is not None and latest["扣非净利(亿元)"] < 0:
            flags.append(f"最新财报({latest['报告期']})扣非净利润为负({latest['扣非净利(亿元)']}亿元)")
        if latest.get("归母净利同比(%)") is not None and latest["归母净利同比(%)"] <= -30.0:
            flags.append(f"最新财报归母净利润同比大幅下滑({latest['归母净利同比(%)']}%)")
        fin_summary = {"ok": True, "quarters": top4, "red_flags": flags}

    unlocks = run_py(
        DATA_DIR / "scripts" / "fetch_corporate_actions.py",
        ["--kind", "unlock", "--code", code, "--start", today, "--end", end_90d, "--json"],
        DATA_DIR,
        45,
    )
    holder_changes = run_py(
        DATA_DIR / "scripts" / "fetch_corporate_actions.py",
        ["--kind", "holder_changes", "--code", code, "--start", start_90d, "--end", today, "--json"],
        DATA_DIR,
        45,
    )
    info = fetch_names([code]).get(code, {})
    res = {
        "code": code,
        "name": info.get("name", ""),
        "industry": info.get("industry", ""),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "quote": run_py(DATA_DIR / "scripts" / "fetch_realtime.py", ["--quote", code, "--json"], DATA_DIR, 30),
        "financials_recent_4q": fin_summary,
        "technical_last_10d": tech,
        "news": run_py(
            DATA_DIR / "scripts" / "fetch_company_news.py",
            ["--code", code, "--days", str(args.news_days), "--json"],
            DATA_DIR,
            45,
        ),
        "upcoming_unlocks_90d": unlocks,
        "recent_holder_changes_90d": holder_changes,
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_scan(args):
    import pandas as pd
    from paper_trading.market_data import MarketDataProvider
    from strategy_lab import strategy_params
    from strategy_lab.strategies import trend_pullback

    regime = get_market_regime()
    effective_slots = min(args.slots, regime.get("recommended_max_slots", args.slots)) if args.respect_regime else args.slots
    per_slot_budget = args.budget / max(1, args.slots)

    provider = MarketDataProvider()
    universe = provider.get_mainboard_universe(as_of=None, top_n=args.top_n)

    def eval_one(code: str):
        try:
            df = provider.get_history(code, count=80)
            if df is None or len(df) < 35:
                return None
            en = trend_pullback(df, strategy_params.TREND_PULLBACK_PARAMS)
            if en is None or en.empty:
                return None
            last = en.iloc[-1]
            prev = en.iloc[-2] if len(en) >= 2 else None
            close = float(last["close"])
            if close <= 0 or close > args.max_price or close * 100 > args.budget * 0.5:
                return None

            ma5 = float(df["close"].tail(5).mean())
            ma20 = float(df["close"].tail(20).mean())
            ma60 = float(df["close"].tail(60).mean()) if len(df) >= 60 else ma20
            dist_ma20_pct = round((close / ma20 - 1.0) * 100.0, 2)
            prev_20d_ret = round((close / float(df.iloc[-21]["close"]) - 1.0) * 100.0, 2) if len(df) >= 21 else 0.0
            rsi_key = f"rsi_{int(strategy_params.TREND_PULLBACK_PARAMS.get('rsi_period', 14))}"
            rsi = float(last[rsi_key]) if rsi_key in last.index and pd.notna(last[rsi_key]) else None
            score = float(last.get("score", 0.0))
            edge = max(score, 0.0) - strategy_params.DEFAULT_ROUNDTRIP_COST_BPS / 10000.0

            is_strict_last = bool(last.get("entry", False)) and edge > 0
            is_strict_prev = bool(prev is not None and prev.get("entry", False)) and (
                max(float(prev.get("score", 0.0)), 0.0) - strategy_params.DEFAULT_ROUNDTRIP_COST_BPS / 10000.0 > 0
            )
            # Near-signal healthy uptrend approaching MA20 pullback (not chased, RSI 40-65, MA5>=MA20>=MA60*0.98)
            is_near = (
                (not is_strict_last)
                and (not is_strict_prev)
                and (close >= ma20)
                and (0.0 <= dist_ma20_pct <= 4.5)
                and (ma5 >= ma20)
                and (ma20 >= ma60 * 0.98)
                and (rsi is not None and 40.0 <= rsi <= 65.0)
                and (prev_20d_ret <= args.max_20d_gain)
            )
            if not (is_strict_last or is_strict_prev or is_near):
                return None

            ts = last["time"]
            sig_date = ts.strftime("%Y-%m-%d") if hasattr(ts, "strftime") else str(ts)[:10]
            return {
                "code": str(code).zfill(6),
                "signal_date": sig_date,
                "price": round(close, 3),
                "one_lot_cny": round(close * 100, 2),
                "suggested_lots": max(1, int(math.floor(per_slot_budget / (close * 100)))),
                "suggested_cost_cny": round(max(1, int(math.floor(per_slot_budget / (close * 100)))) * close * 100, 2),
                "default_stop_loss": round(close * 0.93, 2),
                "ma20": round(ma20, 3),
                "dist_to_ma20_pct": dist_ma20_pct,
                "score": round(score, 6),
                "rsi": None if rsi is None else round(rsi, 2),
                "prev_20d_ret_pct": prev_20d_ret,
                "over_ma20_cap": dist_ma20_pct > args.max_ma20_dev,
                "chase_warning": (prev_20d_ret > args.max_20d_gain) or (dist_ma20_pct > args.max_ma20_dev),
                "is_strict_prev": is_strict_prev,
                "is_strict_last": is_strict_last,
                "is_near": is_near,
            }
        except Exception:
            return None

    hits = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(eval_one, c) for c in universe]
        for f in as_completed(futs):
            r = f.result()
            if r is not None:
                hits.append(r)

    strict_items = [h for h in hits if (h["is_strict_prev"] or h["is_strict_last"]) and not h["over_ma20_cap"]]
    demoted_items = [h for h in hits if (h["is_strict_prev"] or h["is_strict_last"]) and h["over_ma20_cap"]]
    near_items = [h for h in hits if h["is_near"]]

    strict_items.sort(key=lambda x: (x["chase_warning"], -x["score"]))
    demoted_items.sort(key=lambda x: (x["dist_to_ma20_pct"], -x["score"]))
    near_items.sort(key=lambda x: (x["dist_to_ma20_pct"], -x["score"]))

    # Pre-cap before industry lookup so fetch_names stays fast (<5s) even on wide scans
    strict_pool = strict_items[: max(args.max_buys * 3, 15)]
    demoted_pool = demoted_items[:10]
    near_pool = near_items[:15]

    codes_needed = sorted({h["code"] for h in strict_pool + demoted_pool + near_pool})
    name_map = fetch_names(codes_needed)
    for h in strict_pool + demoted_pool + near_pool:
        info = name_map.get(h["code"], {})
        h["name"] = info.get("name", "")
        h["industry"] = info.get("industry", "未知") or "未知"

    def diversify(items, limit, tag=None):
        out = []
        seen_ind = set()
        for it in items:
            ind = it["industry"]
            if ind != "未知" and ind in seen_ind:
                continue
            seen_ind.add(ind)
            clean = {k: v for k, v in it.items() if k not in ("is_strict_prev", "is_strict_last", "is_near", "over_ma20_cap")}
            if tag:
                clean["watch_tag"] = tag
            out.append(clean)
            if len(out) >= limit:
                break
        return out

    strict_out = diversify(strict_pool, args.max_buys)
    demoted_tag = f"偏离MA20>{args.max_ma20_dev:.0f}%，等回踩不追"
    demoted_out = diversify(demoted_pool, 5, tag=demoted_tag)
    near_out = diversify(near_pool, 5)

    output = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "scanned_universe": len(universe),
        "market_regime": regime,
        "smallcap_plan": {
            "total_budget_cny": args.budget,
            "base_slots": args.slots,
            "recommended_open_slots_now": effective_slots,
            "target_per_stock_cny": round(per_slot_budget, 2),
            "industry_cap_per_sector": 1,
            "max_price_cny": args.max_price,
            "anti_chase_20d_threshold_pct": args.max_20d_gain,
            "anti_chase_ma20_dev_cap_pct": args.max_ma20_dev,
            "anti_chase_rule_reminder": "偏离 MA20 超过 8% 或次日高开超 3% 一律不追，优先看回踩支撑区间",
        },
        "strict_buy_candidates": strict_out,
        "pullback_watch_demoted": demoted_out,
        "near_signal_watchlist": near_out,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))


def load_journal() -> list:
    if not JOURNAL_FILE.exists():
        return []
    raw = JOURNAL_FILE.read_text(encoding="utf-8").strip()
    return json.loads(raw) if raw else []


def save_journal(records: list):
    JOURNAL_FILE.parent.mkdir(parents=True, exist_ok=True)
    JOURNAL_FILE.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def _trading_days_between(start_date_str: str, end_date: datetime | None = None) -> int:
    """Approximate weekday trading days elapsed between YYYY-MM-DD and end_date."""
    try:
        start = datetime.strptime(start_date_str[:10], "%Y-%m-%d").date()
        end = (end_date or datetime.now()).date()
        if end <= start:
            return 0
        days = 0
        cur = start + timedelta(days=1)
        while cur <= end:
            if cur.weekday() < 5:
                days += 1
            cur += timedelta(days=1)
        return days
    except Exception:
        return 999


def check_stop_loss_cooldown(records: list, code: str, cooldown_trading_days: int = 5) -> dict | None:
    """Flag if a stock was closed at a stop-loss within the last N trading days."""
    code = str(code).strip().zfill(6)
    for r in reversed(records):
        if str(r.get("code", "")).zfill(6) != code:
            continue
        if r.get("status") != "closed" or not r.get("exit_date"):
            continue
        exit_note = str(r.get("exit_note", ""))
        ret_pct = r.get("realized_return_pct")
        is_stop_loss = ("止损" in exit_note) or (ret_pct is not None and ret_pct <= -6.0)
        if is_stop_loss:
            elapsed = _trading_days_between(r["exit_date"])
            if elapsed <= cooldown_trading_days:
                return {
                    "code": code,
                    "exit_date": r["exit_date"],
                    "exit_note": exit_note,
                    "realized_return_pct": ret_pct,
                    "elapsed_trading_days": elapsed,
                    "remaining_cooldown_days": max(0, cooldown_trading_days - elapsed),
                    "warning": f"该股于 {r['exit_date']} 止损离场（距今 {elapsed} 个交易日），处于5个交易日冷静期内，暂勿急于二次介入。",
                }
    return None


def cmd_log_add(args):
    records = load_journal()
    code = str(args.code).strip().zfill(6)
    cooldown = check_stop_loss_cooldown(records, code)
    price = args.price
    if price is None:
        q = run_py(DATA_DIR / "scripts" / "fetch_realtime.py", ["--quote", code, "--json"], DATA_DIR, 30)
        if q.get("ok") and isinstance(q.get("data"), dict):
            price = q["data"].get("最新价") or q["data"].get("price")
    entry_price = float(price) if price is not None else None
    stop_loss = args.stop_loss
    if stop_loss is None and entry_price is not None:
        stop_loss = round(entry_price * 0.93, 2)

    info = fetch_names([code]).get(code, {})
    entry = {
        "id": len(records) + 1,
        "date": datetime.now().strftime("%Y-%m-%d"),
        "code": code,
        "name": args.name or info.get("name", ""),
        "industry": info.get("industry", "未知"),
        "entry_price": entry_price,
        "lots": args.lots,
        "cost_cny": round(entry_price * 100 * args.lots, 2) if entry_price else None,
        "stop_loss": stop_loss,
        "target_price": args.target_price,
        "reason": args.reason,
        "status": "watching",
    }
    records.append(entry)
    save_journal(records)
    resp = {"ok": True, "added": entry, "total_records": len(records)}
    if cooldown:
        resp["cooldown_warning"] = cooldown
    print(json.dumps(resp, ensure_ascii=False, indent=2))


def cmd_log_close(args):
    records = load_journal()
    target = None
    for r in records:
        if r.get("id") == args.id or (args.code and r.get("code") == str(args.code).zfill(6) and r.get("status") == "watching"):
            target = r
            break
    if not target:
        print(json.dumps({"ok": False, "error": "未找到对应的观察中记录"}, ensure_ascii=False, indent=2))
        return
    exit_price = args.price
    if exit_price is None:
        q = run_py(DATA_DIR / "scripts" / "fetch_realtime.py", ["--quote", target["code"], "--json"], DATA_DIR, 30)
        if q.get("ok") and isinstance(q.get("data"), dict):
            exit_price = q["data"].get("最新价") or q["data"].get("price")
    target["status"] = "closed"
    target["exit_date"] = datetime.now().strftime("%Y-%m-%d")
    target["exit_price"] = float(exit_price) if exit_price is not None else None
    target["exit_note"] = args.note
    if target.get("entry_price") and target.get("exit_price"):
        target["realized_return_pct"] = round((target["exit_price"] / target["entry_price"] - 1) * 100, 2)
        target["realized_pnl_cny"] = round((target["exit_price"] - target["entry_price"]) * 100 * target.get("lots", 1), 2)
    save_journal(records)
    print(json.dumps({"ok": True, "closed": target}, ensure_ascii=False, indent=2))


def cmd_log_review(_args):
    records = load_journal()
    if not records:
        print(json.dumps({"ok": True, "message": "观察账本为空", "market_regime": get_market_regime(), "records": []}, ensure_ascii=False, indent=2))
        return

    import pandas as pd
    from paper_trading.market_data import MarketDataProvider
    from strategy_lab import strategy_params
    from strategy_lab.strategies import trend_pullback

    provider = MarketDataProvider()
    reviewed = []
    wins = 0
    net_wins = 0
    evaluated = 0
    pct_sum = 0.0
    net_pct_sum = 0.0
    total_cost = 0.0
    total_pnl = 0.0
    total_fees = 0.0
    total_net_pnl = 0.0

    for r in records:
        item = dict(r)
        ep = r.get("entry_price")
        lots = r.get("lots", 1)
        if r.get("status") == "closed" and r.get("exit_price") and ep:
            buy_amt = ep * 100 * lots
            sell_amt = r["exit_price"] * 100 * lots
            pct = round((r["exit_price"] / ep - 1) * 100, 2)
            pnl = round((r["exit_price"] - ep) * 100 * lots, 2)
            fees = calc_roundtrip_fees(buy_amt, sell_amt)
            net_pnl = round(pnl - fees["total_fee_cny"], 2)
            net_pct = round(net_pnl / buy_amt * 100, 2) if buy_amt else 0.0
            item["return_pct"] = pct
            item["gross_return_pct"] = pct
            item["sim_pnl_cny"] = pnl
            item["gross_pnl_cny"] = pnl
            item["estimated_fee_cny"] = fees["total_fee_cny"]
            item["estimated_fees"] = fees
            item["net_pnl_cny"] = net_pnl
            item["net_return_pct"] = net_pct
            item["action_signal"] = "已平仓完结"
            evaluated += 1
            pct_sum += pct
            net_pct_sum += net_pct
            total_cost += buy_amt
            total_pnl += pnl
            total_fees += fees["total_fee_cny"]
            total_net_pnl += net_pnl
            if pct > 0:
                wins += 1
            if net_pnl > 0:
                net_wins += 1
            reviewed.append(item)
            continue

        try:
            q = run_py(DATA_DIR / "scripts" / "fetch_realtime.py", ["--quote", r["code"], "--json"], DATA_DIR, 25)
            cur = None
            if q.get("ok") and isinstance(q.get("data"), dict):
                cur = q["data"].get("最新价") or q["data"].get("price")

            df = provider.get_history(r["code"], count=80)
            strategy_exit = False
            max_gain_pct = None
            max_dd_pct = None
            pullback_from_peak_pct = None
            if df is not None and not df.empty:
                df = df.copy()
                df["date_str"] = pd.to_datetime(df["time"]).dt.strftime("%Y-%m-%d")
                en = trend_pullback(df, strategy_params.TREND_PULLBACK_PARAMS)
                if en is not None and not en.empty:
                    strategy_exit = bool(en.iloc[-1].get("exit", False))
                if cur is None:
                    cur = float(df.iloc[-1]["close"])
                since = df[df["date_str"] >= r.get("date", "")]
                if not since.empty and ep:
                    peak = max(float(since["high"].max()), float(cur))
                    trough = min(float(since["low"].min()), float(cur))
                    max_gain_pct = round((peak / ep - 1) * 100, 2)
                    max_dd_pct = round((trough / ep - 1) * 100, 2)
                    pullback_from_peak_pct = round((float(cur) / peak - 1) * 100, 2)

            if cur is not None and ep:
                cur = float(cur)
                buy_amt = ep * 100 * lots
                sell_amt = cur * 100 * lots
                pct = round((cur / ep - 1) * 100, 2)
                pnl = round((cur - ep) * 100 * lots, 2)
                fees = calc_roundtrip_fees(buy_amt, sell_amt)
                net_pnl = round(pnl - fees["total_fee_cny"], 2)
                net_pct = round(net_pnl / buy_amt * 100, 2) if buy_amt else 0.0
                item["current_price"] = cur
                item["return_pct"] = pct
                item["gross_return_pct"] = pct
                item["sim_pnl_cny"] = pnl
                item["gross_pnl_cny"] = pnl
                item["estimated_fee_cny"] = fees["total_fee_cny"]
                item["estimated_fees"] = fees
                item["net_pnl_cny"] = net_pnl
                item["net_return_pct"] = net_pct
                item["max_gain_pct"] = max_gain_pct
                item["max_drawdown_pct"] = max_dd_pct
                item["strategy_exit_triggered"] = strategy_exit

                stop_loss = r.get("stop_loss") or round(ep * 0.93, 2)
                if cur <= stop_loss:
                    item["action_signal"] = f"触发-7%硬止损线(<= {stop_loss})，建议果断离场"
                elif max_gain_pct is not None and max_gain_pct >= 15.0 and pullback_from_peak_pct is not None and pullback_from_peak_pct <= -8.0:
                    item["action_signal"] = f"触发移动止盈(最高+{max_gain_pct}%后回撤{pullback_from_peak_pct}%)，建议锁利"
                elif strategy_exit:
                    item["action_signal"] = "触发策略离场信号(破慢线或RSI过热)，建议果断离场"
                else:
                    item["action_signal"] = "趋势正常，继续观察"

                evaluated += 1
                pct_sum += pct
                net_pct_sum += net_pct
                total_cost += buy_amt
                total_pnl += pnl
                total_fees += fees["total_fee_cny"]
                total_net_pnl += net_pnl
                if pct > 0:
                    wins += 1
                if net_pnl > 0:
                    net_wins += 1
        except Exception as e:
            item["review_error"] = str(e)
        reviewed.append(item)

    summary = {
        "total": len(records),
        "evaluated": evaluated,
        "win_rate_pct": round(wins / evaluated * 100, 1) if evaluated else None,
        "net_win_rate_pct": round(net_wins / evaluated * 100, 1) if evaluated else None,
        "avg_return_pct": round(pct_sum / evaluated, 2) if evaluated else None,
        "avg_net_return_pct": round(net_pct_sum / evaluated, 2) if evaluated else None,
        "portfolio_cost_cny": round(total_cost, 2),
        "portfolio_pnl_cny": round(total_pnl, 2),
        "portfolio_gross_pnl_cny": round(total_pnl, 2),
        "portfolio_ret_pct": round(total_pnl / total_cost * 100, 2) if total_cost else None,
        "portfolio_estimated_fees_cny": round(total_fees, 2),
        "portfolio_net_pnl_cny": round(total_net_pnl, 2),
        "portfolio_net_ret_pct": round(total_net_pnl / total_cost * 100, 2) if total_cost else None,
        "fee_assumption": FEE_CONFIG,
    }
    print(json.dumps({"ok": True, "market_regime": get_market_regime(), "summary": summary, "records": reviewed}, ensure_ascii=False, indent=2))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="A-Share Assistant Unified CLI v3.4")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("market", help="大盘三档红黄绿灯、指数与热门板块")

    p_diag = sub.add_parser("diagnose", help="单股全面诊断、近4期财报与排雷取数")
    p_diag.add_argument("code", help="6位A股代码，如 000001")
    p_diag.add_argument("--news-days", type=int, default=14)

    p_scan = sub.add_parser("scan", help="主板350只流动性扫描（三档红黄绿灯 + 防追高MA20<=8%% + 同行业限1只）")
    p_scan.add_argument("--top-n", type=int, default=350)
    p_scan.add_argument("--max-buys", type=int, default=5)
    p_scan.add_argument("--budget", type=float, default=15000.0)
    p_scan.add_argument("--slots", type=int, default=3)
    p_scan.add_argument("--max-price", type=float, default=50.0)
    p_scan.add_argument("--max-20d-gain", type=float, default=40.0)
    p_scan.add_argument("--max-ma20-dev", type=float, default=8.0, help="严格买点允许偏离MA20的最大百分比(默认8.0%)")
    p_scan.add_argument("--no-regime", dest="respect_regime", action="store_false")

    p_add = sub.add_parser("log-add", help="添加股票到观察账本")
    p_add.add_argument("code")
    p_add.add_argument("name")
    p_add.add_argument("--price", type=float, default=None)
    p_add.add_argument("--lots", type=int, default=1)
    p_add.add_argument("--stop-loss", type=float, default=None)
    p_add.add_argument("--target-price", type=float, default=None)
    p_add.add_argument("--reason", default="")

    p_close = sub.add_parser("log-close", help="结清/平仓某条观察记录")
    p_close.add_argument("--id", type=int, default=None)
    p_close.add_argument("--code", default=None)
    p_close.add_argument("--price", type=float, default=None)
    p_close.add_argument("--note", default="")

    sub.add_parser("log-review", help="复盘观察账本胜率、模拟盈亏与卖出/止损信号")

    args = parser.parse_args()
    {
        "market": cmd_market,
        "diagnose": cmd_diagnose,
        "scan": cmd_scan,
        "log-add": cmd_log_add,
        "log-close": cmd_log_close,
        "log-review": cmd_log_review,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
