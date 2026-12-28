#!/usr/bin/env python3
"""
Strict 2-phase blind walk-forward test for a-share-smallcap-advisor.
Phase 1 (`select`): truncates all price history to <= as_of_date, runs exact
                    trend_pullback + cost + robustness + smallcap price filter,
                    prints ZERO future data.
Phase 2 (`evaluate`): evaluates locked picks from next trading day open / as_of close
                      through today, including max gain, max drawdown, exit signal,
                      and benchmark comparison.
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STRATEGY_SCRIPTS = BASE_DIR / "repos" / "a-share-skill" / "a-share-strategy-mainboard-multi-swing-defensive" / "scripts"
sys.path.insert(0, str(STRATEGY_SCRIPTS))

import pandas as pd
from paper_trading.market_data import MarketDataProvider
from strategy_lab import strategy_params
from strategy_lab.strategies import trend_pullback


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


def _scan_blind_one(provider: MarketDataProvider, code: str, as_of: str, variants: list[dict]):
    try:
        df = provider.get_history(code, count=150)
        if df is None or df.empty:
            return None
        df = df.copy()
        df["date_str"] = pd.to_datetime(df["time"]).dt.strftime("%Y-%m-%d")
        # STRICT TRUNCATION: drop ALL bars after as_of
        df_blind = df[df["date_str"] <= as_of].reset_index(drop=True)
        if len(df_blind) < 35:
            return None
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
        # Compute 20-day return prior to as_of (strictly historical)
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
    provider = MarketDataProvider()
    universe = provider.get_mainboard_universe(as_of=args.as_of, top_n=args.top_n)
    variants = _build_param_variants(
        strategy_params.TREND_PULLBACK_PARAMS,
        strategy_params.ROBUSTNESS_PARAM_GRID,
    )
    hits = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_scan_blind_one, provider, c, args.as_of, variants) for c in universe]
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
                "affordable_candidates": affordable[: args.max_buys],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_evaluate(args):
    provider = MarketDataProvider()
    codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    results = []
    for code in codes:
        df = provider.get_history(code, count=150)
        if df is None or df.empty:
            results.append({"code": code, "error": "no_history"})
            continue
        df = df.copy()
        df["date_str"] = pd.to_datetime(df["time"]).dt.strftime("%Y-%m-%d")
        before = df[df["date_str"] <= args.as_of]
        after = df[df["date_str"] > args.as_of]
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

        # Check if strategy exit triggered during the month
        enriched = trend_pullback(df, strategy_params.TREND_PULLBACK_PARAMS)
        enriched["date_str"] = pd.to_datetime(enriched["time"]).dt.strftime("%Y-%m-%d")
        after_en = enriched[enriched["date_str"] > args.as_of]
        exit_bars = after_en[after_en["exit"] == True]
        first_exit = None
        if not exit_bars.empty:
            eb = exit_bars.iloc[0]
            first_exit = {
                "date": str(eb["date_str"]),
                "close": round(float(eb["close"]), 3),
                "ret_from_t1_open_pct": round((float(eb["close"]) / t1_open - 1) * 100, 2),
            }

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

    # Also check benchmark sh000001 and sh000300 via akshare/provider if available
    benchmarks = {}
    for bcode, bname in [("sh000001", "上证指数"), ("sh000300", "沪深300")]:
        try:
            bdf = provider.get_history(bcode, count=60)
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
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("select")
    p1.add_argument("--as-of", default="2026-11-20")
    p1.add_argument("--top-n", type=int, default=120)
    p1.add_argument("--max-price", type=float, default=80.0)
    p1.add_argument("--max-buys", type=int, default=8)

    p2 = sub.add_parser("evaluate")
    p2.add_argument("--as-of", default="2026-11-20")
    p2.add_argument("--codes", required=True)

    args = parser.parse_args()
    if args.cmd == "select":
        cmd_select(args)
    else:
        cmd_evaluate(args)


if __name__ == "__main__":
    main()
