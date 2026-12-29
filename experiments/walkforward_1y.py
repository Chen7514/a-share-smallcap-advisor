#!/usr/bin/env python3
"""
Strict Zero-Lookahead 1-Year Walk-Forward Backtest (v2 vs v3 Real-World Logic, v3.6)
Compares:
- v2 (guarded): Monthly entry (4 slots) + Daily stop-loss(-7%) / trailing profit / 1-day strategy exit
- v3 (real-world logic):
    1. Industry cap = 1 (multi-source sector fallback via assistant_cli.fetch_names_with_meta)
    2. Market regime filter (HS300 < MA20 -> defensive half slots = 2; HS300 >= MA20 -> 4 slots)
    3. 2-day confirmation for ordinary strategy exit (reduces whipsaw & min-5-CNY fee drag;
       hard -7% stop-loss and trailing take-profit remain immediate!)
- Benchmarks: sh000001 (上证指数), sh000300 (沪深300)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BASE_DIR / "scripts"
STRATEGY_SCRIPTS = BASE_DIR / "repos" / "a-share-skill" / "a-share-strategy-mainboard-multi-swing-defensive" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(STRATEGY_SCRIPTS))

import pandas as pd
from assistant_cli import fetch_names_with_meta
from paper_trading.market_data import MarketDataProvider
from strategy_lab import strategy_params
from strategy_lab.strategies import trend_pullback

INITIAL_CASH = 15000.0
MAX_SLOTS = 4
MAX_PRICE = 80.0
MAX_20D_GAIN = 40.0
TOP_N = 150

_THREAD_LOCAL = threading.local()


def _get_provider() -> MarketDataProvider:
    prov = getattr(_THREAD_LOCAL, "provider", None)
    if prov is None:
        prov = MarketDataProvider()
        _THREAD_LOCAL.provider = prov
    return prov


def buy_fee(amount: float) -> float:
    return max(5.0, amount * 0.00025)


def sell_fee(amount: float) -> float:
    return max(5.0, amount * 0.00025) + amount * 0.0005


def _last_bar_before(df: pd.DataFrame, dt: str):
    past = df.loc[:dt]
    past = past[past.index < dt]
    return past.iloc[-1] if not past.empty else None


def fetch_stock_panel(code: str, hist_count: int):
    try:
        df = _get_provider().get_history(code, count=hist_count)
        if df is None or len(df) < 80:
            return code, None
        df = df.copy()
        df["date"] = pd.to_datetime(df["time"]).dt.strftime("%Y-%m-%d")
        df = df.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
        en = trend_pullback(df, strategy_params.TREND_PULLBACK_PARAMS)
        en["date"] = df["date"].values
        en["prev_20d_ret_pct"] = (en["close"] / en["close"].shift(20) - 1.0) * 100.0
        en["exit_2d"] = en["exit"].astype(bool) & en["exit"].shift(1).fillna(False).astype(bool)
        en = en.set_index("date")
        return code, en
    except Exception:
        return code, None


def run_simulation(
    panel: dict[str, pd.DataFrame],
    trade_dates: list[str],
    hs300_above_ma20: dict[str, bool],
    industry_map: dict[str, str],
    version: str,
) -> dict:
    cash = INITIAL_CASH
    holdings: dict[str, dict] = {}
    trades_log = []
    equity_curve = []
    seen_months = set()
    total_fees = 0.0

    for i, dt in enumerate(trade_dates):
        if i == 0:
            continue
        prev_dt = trade_dates[i - 1]
        ym = dt[:7]
        is_month_start = ym not in seen_months
        if is_month_start:
            seen_months.add(ym)

        # 1. Daily SELLS (strictly causal: latest bar < dt -> today's open)
        to_sell = []
        for code, pos in list(holdings.items()):
            df = panel[code]
            if dt not in df.index or pos["buy_date"] >= dt:
                continue
            prev_bar = df.loc[prev_dt] if prev_dt in df.index else _last_bar_before(df, dt)
            if prev_bar is None:
                continue
            prev_close = float(prev_bar["close"])
            prev_high = float(prev_bar["high"])
            pos["peak_price"] = max(pos["peak_price"], prev_high, prev_close)

            ret_prev = (prev_close / pos["buy_price"] - 1.0) * 100.0
            peak_ret = (pos["peak_price"] / pos["buy_price"] - 1.0) * 100.0
            dd_from_peak = (prev_close / pos["peak_price"] - 1.0) * 100.0

            if ret_prev <= -7.0:
                to_sell.append((code, f"硬止损({ret_prev:.1f}%)"))
            elif peak_ret >= 15.0 and dd_from_peak <= -8.0:
                to_sell.append((code, f"移动止盈(峰+{peak_ret:.1f}%回撤{dd_from_peak:.1f}%)"))
            elif version == "v2" and bool(prev_bar.get("exit", False)):
                to_sell.append((code, "策略离场(1日)"))
            elif version == "v3" and bool(prev_bar.get("exit_2d", False)):
                to_sell.append((code, "策略离场(2日确认)"))

        for code, reason in to_sell:
            pos = holdings.pop(code)
            open_px = float(panel[code].loc[dt]["open"])
            gross = open_px * 100 * pos["lots"]
            fee = sell_fee(gross)
            total_fees += fee
            cash += gross - fee
            cost = pos["buy_price"] * 100 * pos["lots"]
            pnl = gross - fee - cost - pos["buy_fee"]
            trades_log.append({
                "code": code,
                "industry": industry_map.get(code, "未知"),
                "buy_date": pos["buy_date"],
                "sell_date": dt,
                "pnl_cny": round(pnl, 2),
                "ret_pct": round(pnl / cost * 100, 2),
                "reason": reason,
            })

        # 2. Monthly BUY scan
        if version == "v3":
            market_bull = hs300_above_ma20.get(prev_dt, True)
            allowed_slots = MAX_SLOTS if market_bull else 2
        else:
            allowed_slots = MAX_SLOTS

        if is_month_start and len(holdings) < allowed_slots:
            candidates = []
            for code, df in panel.items():
                if code in holdings:
                    continue
                if prev_dt not in df.index or dt not in df.index:
                    continue
                bar = df.loc[prev_dt]
                if not bool(bar.get("entry", False)):
                    continue
                px = float(bar["close"])
                if px > MAX_PRICE or px <= 0:
                    continue
                score = float(bar.get("score", 0.0))
                edge = max(score, 0.0) - strategy_params.DEFAULT_ROUNDTRIP_COST_BPS / 10000.0
                if edge <= 0:
                    continue
                ret20 = float(bar["prev_20d_ret_pct"]) if pd.notna(bar["prev_20d_ret_pct"]) else 0.0
                if ret20 > MAX_20D_GAIN:
                    continue
                candidates.append((score, code, px))

            candidates.sort(reverse=True)
            # Mark suspended holdings at last known close instead of 0
            mkt_val = 0.0
            for c, p in holdings.items():
                cdf = panel[c]
                if dt in cdf.index:
                    px_now = float(cdf.loc[dt]["open"])
                else:
                    past = cdf.loc[:dt]
                    px_now = float(past.iloc[-1]["close"]) if not past.empty else p["buy_price"]
                mkt_val += px_now * 100 * p["lots"]
            total_eq = cash + mkt_val
            target_per_slot = total_eq / MAX_SLOTS

            used_industries = {industry_map.get(c, "未知") for c in holdings}
            for _score, code, _sig_px in candidates:
                if len(holdings) >= allowed_slots:
                    break
                ind = industry_map.get(code, "未知")
                if version == "v3" and ind != "未知" and ind in used_industries:
                    continue

                buy_px = float(panel[code].loc[dt]["open"])
                one_lot = buy_px * 100.0
                if one_lot > cash - 5.0:
                    continue
                alloc = min(target_per_slot, cash - 5.0)
                lots = int(math.floor(alloc / one_lot))
                if lots < 1:
                    if one_lot <= cash - 5.0 and one_lot <= total_eq * 0.55:
                        lots = 1
                    else:
                        continue
                gross = one_lot * lots
                fee = buy_fee(gross)
                if gross + fee > cash:
                    lots -= 1
                    if lots < 1:
                        continue
                    gross = one_lot * lots
                    fee = buy_fee(gross)
                cash -= gross + fee
                total_fees += fee
                holdings[code] = {
                    "lots": lots,
                    "buy_date": dt,
                    "buy_price": buy_px,
                    "buy_fee": fee,
                    "peak_price": buy_px,
                }
                used_industries.add(ind)

        # 3. Daily MTM
        mkt_val = 0.0
        for code, pos in holdings.items():
            df = panel[code]
            if dt in df.index:
                c_px = float(df.loc[dt]["close"])
            else:
                past = df.loc[:dt]
                c_px = float(past.iloc[-1]["close"]) if not past.empty else pos["buy_price"]
            mkt_val += c_px * 100 * pos["lots"]
        equity = cash + mkt_val
        equity_curve.append((dt, round(equity, 2)))

    eq_series = pd.Series([e for _, e in equity_curve])
    running_max = eq_series.cummax()
    dd_series = (eq_series / running_max - 1.0) * 100.0
    max_dd = round(float(dd_series.min()), 2) if not dd_series.empty else 0.0
    final_eq = equity_curve[-1][1] if equity_curve else INITIAL_CASH
    total_ret = round((final_eq / INITIAL_CASH - 1.0) * 100.0, 2)
    wins = sum(1 for t in trades_log if t["pnl_cny"] > 0)
    win_rate = round(wins / len(trades_log) * 100, 1) if trades_log else None
    calmar = round(total_ret / abs(max_dd), 2) if max_dd < 0 else None

    return {
        "version": version,
        "final_equity_cny": final_eq,
        "net_profit_cny": round(final_eq - INITIAL_CASH, 2),
        "total_return_pct": total_ret,
        "max_drawdown_pct": max_dd,
        "return_to_mdd_ratio": calmar,
        "total_fees_cny": round(total_fees, 2),
        "closed_trades_count": len(trades_log),
        "closed_win_rate_pct": win_rate,
    }


def _history_count_for(start_date: str) -> int:
    try:
        dt = datetime.strptime(start_date[:10], "%Y-%m-%d").date()
        elapsed = max(1, (datetime.now().date() - dt).days)
        return max(320, int(elapsed * 0.78) + 80)
    except ValueError:
        return 320


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    default_start = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
    parser = argparse.ArgumentParser(description="1-Year Walk-Forward Backtest (v2 vs v3 Real-World Logic)")
    parser.add_argument("--start-date", default=default_start, help=f"回测起始日期 YYYY-MM-DD（默认近一年 {default_start}）")
    parser.add_argument("--top-n", type=int, default=TOP_N, help=f"主板流动性初筛数量（默认 {TOP_N}）")
    args = parser.parse_args()

    hist_count = _history_count_for(args.start_date)
    provider = _get_provider()
    universe = provider.get_mainboard_universe(as_of=None, top_n=args.top_n)
    info_map, sector_meta = fetch_names_with_meta(universe)
    industry_map = {c: (info_map.get(c, {}).get("industry") or "未知") for c in universe}
    known_ind = sum(1 for v in industry_map.values() if v != "未知")

    panel: dict[str, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(fetch_stock_panel, c, hist_count) for c in universe]
        for f in as_completed(futs):
            code, df = f.result()
            if df is not None and not df.empty:
                panel[code] = df

    hs300_df = provider.get_history("sh000300", count=hist_count).copy()
    hs300_df["date"] = pd.to_datetime(hs300_df["time"]).dt.strftime("%Y-%m-%d")
    hs300_df = hs300_df.sort_values("date").reset_index(drop=True)
    hs300_df["ma20"] = hs300_df["close"].rolling(20).mean()
    hs300_above_ma20 = {
        str(row["date"]): bool(row["close"] >= row["ma20"])
        for _, row in hs300_df.iterrows()
        if pd.notna(row["ma20"])
    }

    sh_df = provider.get_history("sh000001", count=hist_count).copy()
    sh_df["date"] = pd.to_datetime(sh_df["time"]).dt.strftime("%Y-%m-%d")
    sh_win = sh_df[sh_df["date"] >= args.start_date].sort_values("date")
    master_dates = sh_win["date"].tolist()
    if not master_dates:
        raise SystemExit(f"No trading dates found on or after {args.start_date}")

    benchmarks = {}
    for label, bdf in [("上证指数(sh000001)", sh_win), ("沪深300(sh000300)", hs300_df[hs300_df["date"] >= master_dates[0]])]:
        if not bdf.empty:
            c0 = float(bdf.iloc[0]["close"])
            c1 = float(bdf.iloc[-1]["close"])
            benchmarks[label] = {
                "start_close": round(c0, 2),
                "end_close": round(c1, 2),
                "return_pct": round((c1 / c0 - 1.0) * 100.0, 2),
            }

    r_v2 = run_simulation(panel, master_dates, hs300_above_ma20, industry_map, "v2")
    r_v3 = run_simulation(panel, master_dates, hs300_above_ma20, industry_map, "v3")

    print(json.dumps({
        "window": {"start": master_dates[0], "end": master_dates[-1], "days": len(master_dates)},
        "loaded_stocks": len(panel),
        "industry_coverage": f"{known_ind}/{len(universe)}",
        "sector_sources": sector_meta.get("sector_sources", []),
        "caveat": "Universe uses current spot turnover ranking (survivorship bias applies).",
        "benchmarks": benchmarks,
        "v2_baseline": r_v2,
        "v3_realworld_logic": r_v3,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
