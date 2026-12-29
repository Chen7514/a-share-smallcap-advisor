#!/usr/bin/env python3
"""
Strict 2-phase blind walk-forward test for a-share-smallcap-advisor (v3.6).
Phase 1 (`select`): truncates all price history to <= as_of_date, filters stale/suspended
                    tickers, runs trend_pullback + cost + robustness + price filter.
                    NOTE: `get_mainboard_universe` uses current spot turnover if upstream
                    ignores `as_of`, which is documented in the output `caveat` field.
Phase 2 (`evaluate`): evaluates locked picks from next trading day open through today,
                      respecting T+1 exit rule (exits execute on next trading day open).
"""
from __future__ import annotations

import argparse
import itertools
import json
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
from assistant_cli import _clean_code
from paper_trading.market_data import MarketDataProvider
from strategy_lab import strategy_params
from strategy_lab.strategies import trend_pullback

_THREAD_LOCAL = threading.local()


def _get_provider() -> MarketDataProvider:
    prov = getattr(_THREAD_LOCAL, "provider", None)
    if prov is None:
        prov = MarketDataProvider()
        _THREAD_LOCAL.provider = prov
    return prov


def _build_param_variants(base_params: dict, grid: dict) -> list[dict]:
    keys = [k for k, v in grid.items() if isinstance(v, list) and v]
    if not keys:
        return [dict(base_params)]
    values = [list(dict.fromkeys(grid[k])) for k in keys]
    variants = []
    for combo in itertools.product(*values):
        p = dict(base_params)
        for k, v in zip(keys, combo):
            p[k] = v
        variants.append(p)
    return variants


def _entry_consensus(df: pd.DataFrame, variants: list[dict]) -> float:
    if df is None or df.empty or not variants:
        return 0.0
    votes = 0
    valid = 0
    for p in variants:
        try:
            en = trend_pullback(df, p)
            if en is None or en.empty:
                continue
            valid += 1
            if bool(en.iloc[-1].get("entry", False)):
                votes += 1
        except Exception:
            continue
    return votes / valid if valid else 0.0


def _history_count_for(as_of: str, buffer_days: int = 120) -> int:
    try:
        dt = datetime.strptime(as_of[:10], "%Y-%m-%d").date()
        elapsed = max(0, (datetime.now().date() - dt).days)
        return max(150, int(elapsed * 0.78) + buffer_days)
    except ValueError:
        return 150


def _scan_blind_one(code: str, as_of: str, variants: list[dict], hist_count: int):
    try:
        df = _get_provider().get_history(code, count=hist_count)
        if df is None or df.empty:
            return None
        df = df.copy()
        df["date_str"] = pd.to_datetime(df["time"]).dt.strftime("%Y-%m-%d")
        df_blind = df[df["date_str"] <= as_of].reset_index(drop=True)
        if len(df_blind) < 35:
            return None
        last_date = datetime.strptime(str(df_blind.iloc[-1]["date_str"]), "%Y-%m-%d").date()
        as_of_dt = datetime.strptime(as_of[:10], "%Y-%m-%d").date()
        if (as_of_dt - last_date).days > 7:
            return None  # Skip suspended/stale tickers
        enriched = trend_pullback(df_blind, strategy_params.TREND_PULLBACK_PARAMS)
        if enriched is None or enriched.empty:
            return None
        last = enriched.iloc[-1]
        if not bool(last.get("entry", False)):
            return None
        close = float(last["close"])
        score = float(last["score"])
        rsi_key = f"rsi_{int(strategy_params.TREND_PULLBACK_PARAMS.get('rsi_period', 14))}"
        rsi = float(last[rsi_key]) if rsi_key in last.index and pd.notna(last[rsi_key]) else None
        consensus = _entry_consensus(df_blind, variants)
        edge_after_cost = max(score, 0.0) - strategy_params.DEFAULT_ROUNDTRIP_COST_BPS / 10000.0
        if edge_after_cost <= 0 or consensus < strategy_params.ENTRY_CONSENSUS_MIN_DEFAULT:
            return None
        ret_20d = round((close / float(df_blind.iloc[-21]["close"]) - 1) * 100, 2) if len(df_blind) >= 21 else None
        return {
            "code": code,
            "as_of_date": str(last["date_str"]),
            "close": round(close, 3),
            "one_lot_cny": round(close * 100, 2),
            "score": round(score, 6),
            "edge_after_cost": round(edge_after_cost, 6),
            "consensus": round(consensus, 3),
            "rsi": None if rsi is None else round(rsi, 2),
            "prev_20d_ret_pct": ret_20d,
        }
    except Exception:
        return None


def cmd_select(args):
    universe = _get_provider().get_mainboard_universe(as_of=args.as_of, top_n=args.top_n)
    variants = _build_param_variants(
        strategy_params.TREND_PULLBACK_PARAMS,
        strategy_params.ROBUSTNESS_PARAM_GRID,
    )
    hist_count = _history_count_for(args.as_of)
    hits = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_scan_blind_one, c, args.as_of, variants, hist_count) for c in universe]
        for f in as_completed(futs):
            r = f.result()
            if r is not None:
                hits.append(r)

    hits.sort(key=lambda x: x["score"], reverse=True)
    affordable = [h for h in hits if h["close"] <= args.max_price]

    print(
        json.dumps(
            {
                "mode": "BLIND_SELECT_ONLY_NO_FUTURE_DATA",
                "as_of": args.as_of,
                "universe_size": len(universe),
                "total_signals_before_price_filter": len(hits),
                "max_price_cny": args.max_price,
                "caveat": "Signal bars are strictly truncated to <= as_of, but upstream turnover universe uses current spot ranking if as_of is unsupported.",
                "affordable_candidates": affordable[: args.max_buys],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_evaluate(args):
    provider = _get_provider()
    codes = [_clean_code(c) for c in args.codes.split(",") if c.strip()]
    hist_count = _history_count_for(args.as_of)
    results = []
    for code in codes:
        try:
            df = provider.get_history(code, count=hist_count)
        except Exception as exc:
            results.append({"code": code, "error": str(exc)})
            continue
        if df is None or df.empty:
            results.append({"code": code, "error": "no_history"})
            continue
        df = df.copy()
        df["date_str"] = pd.to_datetime(df["time"]).dt.strftime("%Y-%m-%d")
        before = df[df["date_str"] <= args.as_of]
        after = df[df["date_str"] > args.as_of].reset_index(drop=True)
        if before.empty or after.empty:
            results.append({"code": code, "error": "insufficient_window"})
            continue
        asof_row = before.iloc[-1]
        entry_bar = after.iloc[0]  # T+1 next trading day
        latest_bar = after.iloc[-1]

        asof_close = float(asof_row["close"])
        t1_open = float(entry_bar["open"])
        latest_close = float(latest_bar["close"])
        max_high = float(after["high"].max())
        min_low = float(after["low"].min())

        # Enforce A-share T+1: signal can only trigger on >= T+1 close and executes at next bar open
        enriched = trend_pullback(df, strategy_params.TREND_PULLBACK_PARAMS)
        enriched["date_str"] = pd.to_datetime(enriched["time"]).dt.strftime("%Y-%m-%d")
        after_en = enriched[enriched["date_str"] > args.as_of].reset_index(drop=True)
        first_exit = None
        for idx in range(len(after_en) - 1):
            if bool(after_en.iloc[idx].get("exit", False)):
                exec_bar = after_en.iloc[idx + 1]
                exec_open = float(exec_bar["open"])
                first_exit = {
                    "signal_date": str(after_en.iloc[idx]["date_str"]),
                    "exec_date": str(exec_bar["date_str"]),
                    "exec_open": round(exec_open, 3),
                    "ret_from_t1_open_pct": round((exec_open / t1_open - 1) * 100, 2),
                }
                break

        ret_from_asof = round((latest_close / asof_close - 1) * 100, 2)
        ret_from_t1_open = round((latest_close / t1_open - 1) * 100, 2)
        max_gain_pct = round((max_high / t1_open - 1) * 100, 2)
        max_dd_pct = round((min_low / t1_open - 1) * 100, 2)
        one_lot_pnl = round((latest_close - t1_open) * 100, 2)

        results.append(
            {
                "code": code,
                "as_of_date": str(asof_row["date_str"]),
                "as_of_close": round(asof_close, 3),
                "t1_buy_date": str(entry_bar["date_str"]),
                "t1_open": round(t1_open, 3),
                "latest_date": str(latest_bar["date_str"]),
                "latest_close": round(latest_close, 3),
                "ret_from_asof_close_pct": ret_from_asof,
                "ret_from_t1_open_pct": ret_from_t1_open,
                "max_gain_pct": max_gain_pct,
                "max_drawdown_pct": max_dd_pct,
                "one_lot_cost_cny": round(t1_open * 100, 2),
                "one_lot_pnl_cny": one_lot_pnl,
                "first_strategy_exit": first_exit,
            }
        )

    valid = [r for r in results if "ret_from_t1_open_pct" in r]
    avg_ret_t1 = round(sum(r["ret_from_t1_open_pct"] for r in valid) / len(valid), 2) if valid else None
    avg_ret_asof = round(sum(r["ret_from_asof_close_pct"] for r in valid) / len(valid), 2) if valid else None
    win_rate = round(sum(1 for r in valid if r["ret_from_t1_open_pct"] > 0) / len(valid) * 100, 1) if valid else None
    total_cost = round(sum(r["one_lot_cost_cny"] for r in valid), 2) if valid else 0.0
    total_pnl = round(sum(r["one_lot_pnl_cny"] for r in valid), 2) if valid else 0.0

    benchmarks = {}
    for bcode, bname in [("sh000001", "上证指数"), ("sh000300", "沪深300")]:
        try:
            bdf = provider.get_history(bcode, count=hist_count)
            if bdf is not None and not bdf.empty:
                bdf["date_str"] = pd.to_datetime(bdf["time"]).dt.strftime("%Y-%m-%d")
                b_before = bdf[bdf["date_str"] <= args.as_of]
                b_after = bdf[bdf["date_str"] > args.as_of]
                if not b_before.empty and not b_after.empty:
                    c0 = float(b_before.iloc[-1]["close"])
                    c1 = float(b_after.iloc[-1]["close"])
                    benchmarks[bname] = {
                        "start_date": str(b_before.iloc[-1]["date_str"]),
                        "start_close": round(c0, 2),
                        "end_date": str(b_after.iloc[-1]["date_str"]),
                        "end_close": round(c1, 2),
                        "return_pct": round((c1 / c0 - 1) * 100, 2),
                    }
        except Exception:
            pass

    print(
        json.dumps(
            {
                "mode": "EVALUATE_1M_RESULT",
                "as_of": args.as_of,
                "summary": {
                    "count": len(valid),
                    "win_rate_pct": win_rate,
                    "equal_weight_avg_ret_from_t1_open_pct": avg_ret_t1,
                    "equal_weight_avg_ret_from_asof_close_pct": avg_ret_asof,
                    "one_lot_each_total_cost_cny": total_cost,
                    "one_lot_each_total_pnl_cny": total_pnl,
                    "one_lot_each_portfolio_ret_pct": round(total_pnl / total_cost * 100, 2) if total_cost else None,
                },
                "benchmarks": benchmarks,
                "stocks": results,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    default_as_of = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    parser = argparse.ArgumentParser(description="2-phase blind walk-forward test (v3.6)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("select")
    p1.add_argument("--as-of", default=default_as_of)
    p1.add_argument("--top-n", type=int, default=120)
    p1.add_argument("--max-price", type=float, default=80.0)
    p1.add_argument("--max-buys", type=int, default=8)

    p2 = sub.add_parser("evaluate")
    p2.add_argument("--as-of", default=default_as_of)
    p2.add_argument("--codes", required=True)

    args = parser.parse_args()
    if args.cmd == "select":
        cmd_select(args)
    else:
        cmd_evaluate(args)


if __name__ == "__main__":
    main()
