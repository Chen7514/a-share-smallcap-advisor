#!/usr/bin/env python3
"""
A-Share Assistant Unified CLI (v3.5 - Personalized Strategy Profiles + 6 Built-in Styles)
Features:
- User Profile (`config/user_profile.json`): personal budget, slots, risk style, max price, stop-loss, cooldown, industry filters & broker fee settings
- 6 Built-in Strategy Styles backed by `strategy_lab.strategies` (conservative/balanced/oversold/momentum/rotation/leader)
- Dynamic 3-Tier Market Regime Light (HS300 vs MA20/MA60 & MA20 slope) scaled to user's own slot count & style
- Industry exclusion/preference & configurable per-sector concentration cap
- Fundamental Financial Audit in `diagnose`: latest 4 quarters revenue/profit/ROE/debt + automatic red-flag alerts
- Profile-aware stop-loss, trailing take-profit, cooldown & fee deduction in `log-add` / `log-review`
"""
import argparse
import html
import json
import math
import os
import re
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
PROFILE_FILE = BASE_DIR / "config" / "user_profile.json"
SECTOR_CACHE_FILE = BASE_DIR / "cache" / "sector_info_cache.json"
SECTOR_CACHE_TTL_SEC = 30 * 86400

# Default A-share fee rates for small-capital realism (set commission_min_cny=0 if 免五 is enabled)
DEFAULT_FEE_CONFIG = {
    "commission_rate": 0.00025,    # 万2.5 each side
    "commission_min_cny": 5.0,     # 单边最低5元 (免五账户可调为0)
    "transfer_fee_rate": 0.00001,  # 过户费 万0.1 each side
    "stamp_duty_rate": 0.0005,     # 印花税 千0.5 sell side only
}
FEE_CONFIG = dict(DEFAULT_FEE_CONFIG)

STYLE_PRESETS = {
    "conservative": {
        "label": "保守低波型",
        "strategy": "low_vol_breakout",
        "description": "偏重低波动蓄势突破，严控追高和回撤，适合稳健保守新手。",
        "stop_loss_pct": 5.0,
        "trailing_trigger_pct": 12.0,
        "trailing_drawdown_pct": 6.0,
        "max_ma20_dev": 6.0,
        "max_20d_gain": 25.0,
        "cooldown_trading_days": 7,
        "respect_regime": True,
        "red_light_max_slots": 0,
    },
    "balanced": {
        "label": "稳健趋势型",
        "strategy": "trend_pullback",
        "description": "上升趋势回踩买点，平衡胜率与风险，适合大多数普通投资者。",
        "stop_loss_pct": 7.0,
        "trailing_trigger_pct": 15.0,
        "trailing_drawdown_pct": 8.0,
        "max_ma20_dev": 8.0,
        "max_20d_gain": 40.0,
        "cooldown_trading_days": 5,
        "respect_regime": True,
        "red_light_max_slots": 0,
    },
    "oversold": {
        "label": "超跌低吸型",
        "strategy": "mean_revert",
        "description": "逆势寻找短期急跌偏离均线的反弹机会，红灯期允许1仓轻仓试错。",
        "stop_loss_pct": 7.0,
        "trailing_trigger_pct": 12.0,
        "trailing_drawdown_pct": 6.0,
        "max_ma20_dev": 10.0,
        "max_20d_gain": 30.0,
        "cooldown_trading_days": 5,
        "respect_regime": True,
        "red_light_max_slots": 1,
    },
    "momentum": {
        "label": "波段动量型",
        "strategy": "breakout_momentum",
        "description": "跟踪均线多头与放量突破机会，允许更高弹性与稍宽止损。",
        "stop_loss_pct": 8.0,
        "trailing_trigger_pct": 20.0,
        "trailing_drawdown_pct": 8.0,
        "max_ma20_dev": 12.0,
        "max_20d_gain": 55.0,
        "cooldown_trading_days": 5,
        "respect_regime": True,
        "red_light_max_slots": 0,
    },
    "rotation": {
        "label": "强势轮动型",
        "strategy": "event_rotation_defensive",
        "description": "聚焦短期动量与波动率可控的轮动标的，快进快出。",
        "stop_loss_pct": 7.0,
        "trailing_trigger_pct": 12.0,
        "trailing_drawdown_pct": 6.0,
        "max_ma20_dev": 10.0,
        "max_20d_gain": 45.0,
        "cooldown_trading_days": 3,
        "respect_regime": True,
        "red_light_max_slots": 0,
    },
    "leader": {
        "label": "激进龙头型",
        "strategy": "mainboard_leader_trend",
        "description": "追踪主板趋势龙头突破，高波动高收益弹性，仅适合风险承受能力较强者。",
        "stop_loss_pct": 9.0,
        "trailing_trigger_pct": 25.0,
        "trailing_drawdown_pct": 10.0,
        "max_ma20_dev": 15.0,
        "max_20d_gain": 65.0,
        "cooldown_trading_days": 3,
        "respect_regime": True,
        "red_light_max_slots": 0,
    },
}

ONBOARDING_QUESTIONS = [
    "1. 可用总资金（budget_cny，例如 10000 / 30000 / 100000）",
    "2. 期望分仓数（slots，留空将按资金规模自动建议 3~6 仓）",
    "3. 风险与策略风格（style，6 选 1：conservative保守低波 / balanced稳健趋势 / oversold超跌低吸 / momentum波段动量 / rotation强势轮动 / leader激进龙头）",
    "4. 单股最高股价上限（max_price_cny，留空将按每仓预算自动换算）",
    "5. 单笔可接受的最大止损比例（stop_loss_pct，例如 5 / 7 / 8）",
    "6. 想排除或偏好的行业（exclude_industries / prefer_industries，例如排除 银行,地产；偏好 电子,医药）",
    "7. 券商佣金是否免五（免五则 commission_min_cny=0，否则默认 5 元）",
]


def suggest_slots(budget_cny: float) -> int:
    if budget_cny <= 20000:
        return 3
    if budget_cny <= 60000:
        return 4
    if budget_cny <= 200000:
        return 5
    return 6


def suggest_max_price(budget_cny: float, slots: int) -> float:
    per_slot = budget_cny / max(1, slots)
    return float(round(min(300.0, max(20.0, per_slot / 100.0)), 0))


def _parse_csv_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    parts = [x.strip() for x in str(raw).replace("，", ",").split(",")]
    return [x for x in parts if x]


def _fail(message: str, code: int = 2) -> None:
    print(json.dumps({"ok": False, "error": message}, ensure_ascii=False, indent=2))
    sys.exit(code)


def _validate_range(val, label: str, *, min_val=None, max_val=None, min_inclusive: bool = True, max_inclusive: bool = True) -> None:
    if val is None:
        return
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        _fail(f"参数 {label} 必须是有效数值（收到：{val}）")
    if min_val is not None:
        if (min_inclusive and val < min_val) or (not min_inclusive and val <= min_val):
            op = ">=" if min_inclusive else ">"
            _fail(f"参数 {label} 必须 {op} {min_val}（收到：{val}）")
    if max_val is not None:
        if (max_inclusive and val > max_val) or (not max_inclusive and val >= max_val):
            op = "<=" if max_inclusive else "<"
            _fail(f"参数 {label} 必须 {op} {max_val}（收到：{val}）")


def _clean_code(code: str | None) -> str:
    s = str(code or "").strip().lower()
    for prefix in ("sh", "sz", "bj"):
        if s.startswith(prefix) and len(s) > 6:
            s = s[len(prefix):]
    for suffix in (".sh", ".sz", ".bj", ".xshg", ".xshe"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    return s.strip().zfill(6)


def _validate_code(code: str | None) -> str:
    raw = str(code or "").strip().upper()
    if not raw:
        _fail("股票代码不能为空，请输入6位A股代码（如 000001 或 sh600519）")
    cleaned = re.sub(r"^(SH|SZ|BJ)\.?", "", raw)
    cleaned = re.sub(r"\.(XSHG|XSHE|SH|SZ|BJ)$", "", cleaned)
    if not re.fullmatch(r"\d{6}", cleaned):
        _fail(f"无效的股票代码：{code}。请输入6位数字A股代码，或带 SH/SZ/BJ、.SH/.SZ/.BJ 前后缀。")
    return cleaned


def load_profile() -> dict:
    configured = False
    raw: dict = {}
    if PROFILE_FILE.exists():
        try:
            text = PROFILE_FILE.read_text(encoding="utf-8").strip()
            if text:
                raw = json.loads(text)
                configured = bool(raw.get("configured", True))
        except Exception:
            raw = {}
    style_key = raw.get("style", "balanced")
    if style_key not in STYLE_PRESETS:
        style_key = "balanced"
    preset = STYLE_PRESETS[style_key]
    budget = float(raw.get("budget_cny", 15000.0))
    slots = int(raw.get("slots", suggest_slots(budget)))
    fee_raw = raw.get("fee_config") if isinstance(raw.get("fee_config"), dict) else {}
    fee_cfg = {
        "commission_rate": float(fee_raw.get("commission_rate", DEFAULT_FEE_CONFIG["commission_rate"])),
        "commission_min_cny": float(fee_raw.get("commission_min_cny", DEFAULT_FEE_CONFIG["commission_min_cny"])),
        "transfer_fee_rate": float(fee_raw.get("transfer_fee_rate", DEFAULT_FEE_CONFIG["transfer_fee_rate"])),
        "stamp_duty_rate": float(fee_raw.get("stamp_duty_rate", DEFAULT_FEE_CONFIG["stamp_duty_rate"])),
    }
    return {
        "configured": configured,
        "updated_at": raw.get("updated_at"),
        "budget_cny": budget,
        "slots": slots,
        "style": style_key,
        "style_label": preset["label"],
        "strategy": preset["strategy"],
        "max_price_cny": float(raw.get("max_price_cny", suggest_max_price(budget, slots))),
        "stop_loss_pct": float(raw.get("stop_loss_pct", preset["stop_loss_pct"])),
        "trailing_trigger_pct": float(raw.get("trailing_trigger_pct", preset["trailing_trigger_pct"])),
        "trailing_drawdown_pct": float(raw.get("trailing_drawdown_pct", preset["trailing_drawdown_pct"])),
        "cooldown_trading_days": int(raw.get("cooldown_trading_days", preset["cooldown_trading_days"])),
        "max_ma20_dev": float(raw.get("max_ma20_dev", preset["max_ma20_dev"])),
        "max_20d_gain": float(raw.get("max_20d_gain", preset["max_20d_gain"])),
        "industry_cap": int(raw.get("industry_cap", 1)),
        "excluded_industries": list(raw.get("excluded_industries", [])),
        "preferred_industries": list(raw.get("preferred_industries", [])),
        "respect_regime": bool(raw.get("respect_regime", preset["respect_regime"])),
        "fee_config": fee_cfg,
    }


def save_profile(profile: dict) -> dict:
    PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
    to_save = dict(profile)
    to_save["configured"] = True
    to_save["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    PROFILE_FILE.write_text(json.dumps(to_save, ensure_ascii=False, indent=2), encoding="utf-8")
    return to_save


def calc_roundtrip_fees(buy_amount: float, sell_amount: float, fee_cfg: dict | None = None) -> dict:
    """Estimate A-share round-trip trading fees for a single buy+sell position."""
    cfg = fee_cfg or DEFAULT_FEE_CONFIG
    buy_comm = max(cfg["commission_min_cny"], buy_amount * cfg["commission_rate"])
    sell_comm = max(cfg["commission_min_cny"], sell_amount * cfg["commission_rate"])
    buy_transfer = buy_amount * cfg["transfer_fee_rate"]
    sell_transfer = sell_amount * cfg["transfer_fee_rate"]
    sell_stamp = sell_amount * cfg["stamp_duty_rate"]
    total_fee = buy_comm + sell_comm + buy_transfer + sell_transfer + sell_stamp
    comm_wan = round(cfg["commission_rate"] * 10000, 2)
    min_note = "免五" if cfg["commission_min_cny"] == 0 else f"单边最低{cfg['commission_min_cny']:g}元"
    return {
        "buy_commission_cny": round(buy_comm, 2),
        "sell_commission_cny": round(sell_comm, 2),
        "transfer_fee_cny": round(buy_transfer + sell_transfer, 2),
        "stamp_duty_cny": round(sell_stamp, 2),
        "total_fee_cny": round(total_fee, 2),
        "fee_note": f"万{comm_wan}佣金({min_note})+双边过户费万0.1+卖出印花税千0.5",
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


def _summarize_sector_error(raw_err: str) -> str:
    text = str(raw_err or "").strip()
    if not text:
        return "行业接口请求失败"
    extracted = None
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                if obj.get("error"):
                    extracted = str(obj["error"])
                elif isinstance(obj.get("data"), list):
                    for row in obj["data"]:
                        if isinstance(row, dict) and row.get("error"):
                            extracted = str(row["error"])
                            break
        except Exception:
            pass
    summary = re.sub(r"\s+", " ", extracted or text).strip()
    return summary[:120] + ("..." if len(summary) > 120 else "")


def _clean_sector_value(val: str | None) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", "", str(val or ""))).strip()
    if s in ("", "-", "--", "—", "暂无", "未知", "None", "null"):
        return ""
    return s


def _parse_sina_industry_html(html_text: str) -> tuple[str, str]:
    """Parse stock short name and industry from Sina CorpOtherInfo HTML page."""
    text = str(html_text or "")
    t_match = re.search(r"<title>([^<(]+)\(", text)
    name = _clean_sector_value(t_match.group(1)) if t_match else ""
    i_match = re.search(r"所属行业板块.*?<td[^>]*>(.*?)</td>", text, re.S)
    industry = _clean_sector_value(i_match.group(1)) if i_match else ""
    return name, industry


def _fetch_sina_sector_one(code: str, timeout: int = 8) -> dict | None:
    try:
        import requests

        url = f"https://vip.stock.finance.sina.com.cn/corp/go.php/vCI_CorpOtherInfo/stockid/{code}/menu_num/5.phtml"
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
        if resp.status_code != 200:
            return None
        html_text = resp.content.decode("gb18030", errors="replace")
        name, industry = _parse_sina_industry_html(html_text)
        if name or industry:
            return {"name": name, "industry": industry}
    except Exception:
        pass
    return None


def _fetch_cninfo_sector_one(code: str) -> dict | None:
    try:
        import akshare as ak

        df = ak.stock_profile_cninfo(symbol=code)
        if df is not None and not df.empty:
            row = df.iloc[0]
            name = _clean_sector_value(row.get("A股简称"))
            industry = _clean_sector_value(row.get("所属行业"))
            if name or industry:
                return {"name": name, "industry": industry}
    except Exception:
        pass
    return None


def _load_sector_cache() -> dict:
    if not SECTOR_CACHE_FILE.exists():
        return {}
    try:
        raw = json.loads(SECTOR_CACHE_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _save_sector_cache(cache: dict) -> None:
    try:
        SECTOR_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        SECTOR_CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def fetch_names_with_meta(codes: list[str]) -> tuple[dict[str, dict], dict]:
    """Multi-source stock name & industry resolver: Cache -> Eastmoney -> Sina -> CNINFO -> A-code name cache."""
    codes = [str(c).zfill(6) for c in dict.fromkeys(codes) if c]
    if not codes:
        return {}, {
            "sector_ok": True,
            "sector_error": None,
            "sector_sources": [],
            "fallback_used": False,
            "fallback_note": None,
        }

    now_ts = datetime.now().timestamp()
    cache = _load_sector_cache()
    cache_dirty = False
    out: dict[str, dict] = {}
    sources_used: set[str] = set()
    primary_error: str | None = None

    # Layer 0: 30-day persistent local cache
    for c in codes:
        entry = cache.get(c)
        if isinstance(entry, dict) and entry.get("industry"):
            age = now_ts - float(entry.get("ts", 0))
            if 0 <= age < SECTOR_CACHE_TTL_SEC:
                out[c] = {
                    "name": str(entry.get("name") or ""),
                    "industry": str(entry.get("industry") or ""),
                }
                sources_used.add("cache")

    # Layer 1: Eastmoney primary source
    need_em = [c for c in codes if not out.get(c, {}).get("industry")]
    if need_em:
        res = run_py(DATA_DIR / "scripts" / "fetch_sector_info.py", need_em + ["--no-concepts", "--json"], DATA_DIR, 45)
        if res.get("ok") and isinstance(res.get("data"), dict):
            rows = res["data"].get("data", [])
            em_hit = False
            for row in rows:
                c = str(row.get("code", "")).zfill(6)
                name = _clean_sector_value(row.get("name"))
                ind = _clean_sector_value(row.get("industry"))
                if name or ind:
                    out.setdefault(c, {"name": "", "industry": ""})
                    if name and not out[c]["name"]:
                        out[c]["name"] = name
                    if ind:
                        out[c]["industry"] = ind
                        cache[c] = {"name": out[c]["name"], "industry": ind, "source": "eastmoney", "ts": now_ts}
                        cache_dirty = True
                        em_hit = True
            if em_hit:
                sources_used.add("eastmoney")
            elif not rows:
                primary_error = "行业接口返回空数据"
            else:
                first_err = next((str(r.get("error")) for r in rows if r.get("error")), "")
                if first_err:
                    primary_error = _summarize_sector_error(first_err)
        else:
            primary_error = _summarize_sector_error(res.get("error") or "东财行业接口请求失败")

    # Layer 2: Sina CorpOtherInfo fallback (fast concurrent HTTP)
    need_sina = [c for c in codes if not out.get(c, {}).get("industry")]
    if need_sina:
        sina_hit = False
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(_fetch_sina_sector_one, c): c for c in need_sina}
            for fut in as_completed(futs):
                c = futs[fut]
                info = fut.result()
                if not info:
                    continue
                out.setdefault(c, {"name": "", "industry": ""})
                if info.get("name") and not out[c]["name"]:
                    out[c]["name"] = info["name"]
                if info.get("industry"):
                    out[c]["industry"] = info["industry"]
                    cache[c] = {"name": out[c]["name"], "industry": info["industry"], "source": "sina", "ts": now_ts}
                    cache_dirty = True
                    sina_hit = True
        if sina_hit:
            sources_used.add("sina_fallback")

    # Layer 3: CNINFO fallback via AkShare
    need_cninfo = [c for c in codes if not out.get(c, {}).get("industry")]
    if need_cninfo:
        cninfo_hit = False
        for c in need_cninfo:
            info = _fetch_cninfo_sector_one(c)
            if not info:
                continue
            out.setdefault(c, {"name": "", "industry": ""})
            if info.get("name") and not out[c]["name"]:
                out[c]["name"] = info["name"]
            if info.get("industry"):
                out[c]["industry"] = info["industry"]
                cache[c] = {"name": out[c]["name"], "industry": info["industry"], "source": "cninfo", "ts": now_ts}
                cache_dirty = True
                cninfo_hit = True
        if cninfo_hit:
            sources_used.add("cninfo_fallback")

    if cache_dirty:
        _save_sector_cache(cache)

    # Layer 4: Name-only fallback (existing A-code name cache)
    missing_name = [c for c in codes if not out.get(c, {}).get("name")]
    if missing_name:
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
            for c in missing_name:
                if c in code_map:
                    out.setdefault(c, {"name": "", "industry": ""})
                    out[c]["name"] = code_map[c]
        except Exception:
            pass

    filled_count = sum(1 for c in codes if out.get(c, {}).get("industry"))
    fallback_sources = [s for s in ("sina_fallback", "cninfo_fallback") if s in sources_used]
    fallback_used = bool(fallback_sources)
    fallback_note = None
    if fallback_used and primary_error:
        fallback_note = f"东财行业接口暂不可用，已自动切换至兜底数据源（{'+'.join(fallback_sources)}）并写入本地缓存。"

    if filled_count == len(codes):
        sector_ok = True
        sector_error = None
    elif filled_count > 0:
        sector_ok = True
        sector_error = primary_error
    else:
        sector_ok = False
        sector_error = primary_error or "东财/新浪/巨潮行业接口均未返回数据"

    meta = {
        "sector_ok": sector_ok,
        "sector_error": sector_error,
        "sector_sources": sorted(sources_used),
        "fallback_used": fallback_used,
        "fallback_note": fallback_note,
    }
    return out, meta


def fetch_names(codes: list[str]) -> dict[str, dict]:
    out, _ = fetch_names_with_meta(codes)
    return out


def get_market_regime(profile: dict | None = None) -> dict:
    """3-tier HS300 market regime light dynamically scaled to user's profile slots & style."""
    prof = profile or load_profile()
    base_slots = max(1, int(prof.get("slots", 3)))
    style_key = prof.get("style", "balanced")
    preset = STYLE_PRESETS.get(style_key, STYLE_PRESETS["balanced"])
    yellow_slots = 1 if base_slots <= 2 else max(1, base_slots // 2)
    red_slots = int(preset.get("red_light_max_slots", 0))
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
                light = f"绿灯(趋势偏多，正常最多{base_slots}仓)"
                max_slots = base_slots
            elif (not above_ma60) or ma20_falling:
                light_level = "red"
                reasons = []
                if not above_ma60:
                    reasons.append("跌破60日线")
                if ma20_falling:
                    reasons.append(f"MA20近5日下行({ma20_slope_5d_pct:+.2f}%)")
                tail_msg = f"空仓休息只看不动" if red_slots == 0 else f"逆势风格最多轻仓{red_slots}仓试错"
                light = f"红灯(跌破20日线且{'/'.join(reasons)}，{tail_msg})"
                max_slots = red_slots
            else:
                light_level = "yellow"
                light = f"黄灯(跌破20日线但守住60日线且MA20未走坏，防守最多{yellow_slots}仓)"
                max_slots = yellow_slots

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
        return {"light_level": "unknown", "light": f"未知(默认按个人配置最多{base_slots}仓)", "recommended_max_slots": base_slots, "error": str(e)}
    return {"light_level": "unknown", "light": f"未知(默认按个人配置最多{base_slots}仓)", "recommended_max_slots": base_slots}


def cmd_profile_show(_args):
    prof = load_profile()
    styles = [
        {
            "key": k,
            "label": v["label"],
            "strategy": v["strategy"],
            "description": v["description"],
            "stop_loss_pct": v["stop_loss_pct"],
            "max_ma20_dev": v["max_ma20_dev"],
            "max_20d_gain": v["max_20d_gain"],
        }
        for k, v in STYLE_PRESETS.items()
    ]
    print(json.dumps({
        "ok": True,
        "configured": prof["configured"],
        "profile_file": str(PROFILE_FILE),
        "profile": prof,
        "available_styles": styles,
        "onboarding_questions": ONBOARDING_QUESTIONS,
    }, ensure_ascii=False, indent=2))


def cmd_profile_set(args):
    # Strict validation BEFORE loading/saving anything
    _validate_range(args.budget, "budget", min_val=0, max_val=1e10, min_inclusive=False)
    _validate_range(args.slots, "slots", min_val=1, max_val=20)
    _validate_range(args.max_price, "max_price", min_val=0, max_val=10000, min_inclusive=False)
    _validate_range(args.stop_loss_pct, "stop_loss_pct", min_val=0, max_val=100, min_inclusive=False, max_inclusive=False)
    _validate_range(args.trailing_trigger_pct, "trailing_trigger_pct", min_val=0, max_val=500, min_inclusive=False)
    _validate_range(args.trailing_drawdown_pct, "trailing_drawdown_pct", min_val=0, max_val=100, min_inclusive=False, max_inclusive=False)
    _validate_range(args.cooldown_days, "cooldown_days", min_val=0, max_val=250)
    _validate_range(args.max_ma20_dev, "max_ma20_dev", min_val=0, max_val=200, min_inclusive=False)
    _validate_range(args.max_20d_gain, "max_20d_gain", min_val=0, max_val=500, min_inclusive=False)
    _validate_range(args.industry_cap, "industry_cap", min_val=1, max_val=20)
    _validate_range(args.commission_rate, "commission_rate", min_val=0, max_val=0.05)
    _validate_range(args.commission_min, "commission_min", min_val=0, max_val=1000)

    current = load_profile()
    style_key = args.style if args.style is not None else current["style"]
    preset = STYLE_PRESETS[style_key]
    budget = float(args.budget) if args.budget is not None else float(current["budget_cny"])
    if args.slots is not None:
        slots = int(args.slots)
    elif current["configured"] and args.budget is None:
        slots = int(current["slots"])
    else:
        slots = suggest_slots(budget)
    if args.max_price is not None:
        max_price = float(args.max_price)
    elif current["configured"] and args.budget is None and args.slots is None:
        max_price = float(current["max_price_cny"])
    else:
        max_price = suggest_max_price(budget, slots)
    style_changed = args.style is not None and args.style != current["style"]

    fee_cfg = dict(current["fee_config"])
    if args.commission_rate is not None:
        fee_cfg["commission_rate"] = float(args.commission_rate)
    if args.commission_min is not None:
        fee_cfg["commission_min_cny"] = float(args.commission_min)

    profile = {
        "budget_cny": budget,
        "slots": slots,
        "style": style_key,
        "style_label": preset["label"],
        "strategy": preset["strategy"],
        "max_price_cny": max_price,
        "stop_loss_pct": float(args.stop_loss_pct) if args.stop_loss_pct is not None else (preset["stop_loss_pct"] if style_changed else current["stop_loss_pct"]),
        "trailing_trigger_pct": float(args.trailing_trigger_pct) if args.trailing_trigger_pct is not None else (preset["trailing_trigger_pct"] if style_changed else current["trailing_trigger_pct"]),
        "trailing_drawdown_pct": float(args.trailing_drawdown_pct) if args.trailing_drawdown_pct is not None else (preset["trailing_drawdown_pct"] if style_changed else current["trailing_drawdown_pct"]),
        "cooldown_trading_days": int(args.cooldown_days) if args.cooldown_days is not None else (preset["cooldown_trading_days"] if style_changed else current["cooldown_trading_days"]),
        "max_ma20_dev": float(args.max_ma20_dev) if args.max_ma20_dev is not None else (preset["max_ma20_dev"] if style_changed else current["max_ma20_dev"]),
        "max_20d_gain": float(args.max_20d_gain) if args.max_20d_gain is not None else (preset["max_20d_gain"] if style_changed else current["max_20d_gain"]),
        "industry_cap": int(args.industry_cap) if args.industry_cap is not None else current["industry_cap"],
        "excluded_industries": _parse_csv_list(args.exclude_industries) if args.exclude_industries is not None else current["excluded_industries"],
        "preferred_industries": _parse_csv_list(args.prefer_industries) if args.prefer_industries is not None else current["preferred_industries"],
        "respect_regime": preset["respect_regime"] if args.respect_regime is None else bool(args.respect_regime),
        "fee_config": fee_cfg,
    }
    saved = save_profile(profile)
    print(json.dumps({"ok": True, "saved": saved, "profile_file": str(PROFILE_FILE)}, ensure_ascii=False, indent=2))


def cmd_market(_args):
    prof = load_profile()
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
    warnings = []
    hot_stale = False
    hot_dq = "unknown"
    hot_updated_at = None
    if hot_sectors.get("ok") and isinstance(hot_sectors.get("data"), dict):
        hd = hot_sectors["data"]
        hmeta = hd.get("meta") if isinstance(hd.get("meta"), dict) else {}
        hot_stale = bool(hmeta.get("stale") or hd.get("stale"))
        hot_dq = hd.get("data_quality") or hmeta.get("data_quality") or ("stale" if hot_stale else "unknown")
        hot_updated_at = hmeta.get("updatedAt") or hmeta.get("tradeDate") or hd.get("tradeDate")
        if hot_stale:
            warnings.append(f"热门板块数据来自旧快照（stale=true，更新时间/交易日：{hot_updated_at or '未知'}，来源：dang-invest.com），请勿当作实时盘面热点。")
    else:
        hot_dq = "unavailable"
        warnings.append("热门板块接口抓取失败，请稍后重试或结合联网搜索补全。")
    if not indices.get("ok"):
        warnings.append("主要指数实时行情抓取失败。")
    regime = get_market_regime(prof)
    if regime.get("light_level") == "unknown":
        warnings.append("沪深300红黄绿灯数据暂时未知。")
    dq_status = "stale" if hot_stale else ("degraded" if (not hot_sectors.get("ok") or not indices.get("ok") or regime.get("light_level") == "unknown") else "ok")
    res = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "profile_configured": prof["configured"],
        "active_profile_summary": {
            "budget_cny": prof["budget_cny"],
            "slots": prof["slots"],
            "style": prof["style"],
            "style_label": prof["style_label"],
            "strategy": prof["strategy"],
        },
        "data_quality": {
            "status": dq_status,
            "hot_sectors_stale": hot_stale,
            "hot_sectors_data_quality": hot_dq,
            "hot_sectors_updated_at": hot_updated_at,
            "hot_sectors_source": "dang-invest.com",
            "warnings": warnings,
        },
        "market_regime": regime,
        "indices": indices,
        "hot_sectors": hot_sectors,
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_diagnose(args):
    code = _validate_code(args.code)
    _validate_range(args.news_days, "news_days", min_val=1, max_val=366)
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
    news = run_py(
        DATA_DIR / "scripts" / "fetch_company_news.py",
        ["--code", code, "--days", str(args.news_days), "--json"],
        DATA_DIR,
        45,
    )
    if news.get("ok") and isinstance(news.get("data"), dict):
        nd = news["data"]
        nstatus = nd.get("status", "unknown")
        nitems = nd.get("data") if isinstance(nd.get("data"), list) else []
        nsources = (nd.get("meta") or {}).get("sources") or []
        failed_sources = [s.get("source") for s in nsources if isinstance(s, dict) and s.get("status") in ("error", "timeout")]
        news["news_status"] = nstatus
        news["failed_sources"] = failed_sources
        if failed_sources and not nitems:
            news["ok"] = False
            news["data_quality"] = "source_failed"
            news["warning"] = f"部分/全部新闻源抓取失败（{', '.join(failed_sources)}），结果为空不代表无公告或无舆情。"
        elif failed_sources:
            news["data_quality"] = "partial"
            news["warning"] = f"部分新闻源抓取失败（{', '.join(failed_sources)}），当前仅展示成功获取的条目。"
        else:
            news["data_quality"] = "ok" if nitems else "empty"

    info_map, sector_meta = fetch_names_with_meta([code])
    info = info_map.get(code, {})
    quote = run_py(DATA_DIR / "scripts" / "fetch_realtime.py", ["--quote", code, "--json"], DATA_DIR, 30)

    dq_warnings = []
    if not quote.get("ok"):
        dq_warnings.append("实时行情抓取失败")
    if not fin_summary.get("ok"):
        dq_warnings.append("近4期财报数据抓取失败或为空")
    if not tech.get("ok"):
        dq_warnings.append(f"技术指标模块失败：{tech.get('error', '未知错误')}")
    if not news.get("ok"):
        dq_warnings.append(news.get("warning") or "新闻/公告源抓取失败")
    elif news.get("data_quality") == "partial":
        dq_warnings.append(news.get("warning"))
    if not info.get("industry"):
        dq_warnings.append(f"行业信息抓取失败（{sector_meta.get('sector_error') or '未知错误'}）")

    res = {
        "code": code,
        "name": info.get("name", ""),
        "industry": info.get("industry", ""),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data_quality": {
            "status": "degraded" if dq_warnings else "ok",
            "sector_sources": sector_meta.get("sector_sources", []),
            "sector_fallback_note": sector_meta.get("fallback_note"),
            "warnings": dq_warnings,
        },
        "quote": quote,
        "financials_recent_4q": fin_summary,
        "technical_last_10d": tech,
        "news": news,
        "upcoming_unlocks_90d": unlocks,
        "recent_holder_changes_90d": holder_changes,
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_scan(args):
    _validate_range(args.top_n, "top_n", min_val=1, max_val=5000)
    _validate_range(args.max_buys, "max_buys", min_val=1, max_val=50)
    _validate_range(args.budget, "budget", min_val=0, max_val=1e10, min_inclusive=False)
    _validate_range(args.slots, "slots", min_val=1, max_val=20)
    _validate_range(args.max_price, "max_price", min_val=0, max_val=10000, min_inclusive=False)
    _validate_range(args.max_20d_gain, "max_20d_gain", min_val=0, max_val=500, min_inclusive=False)
    _validate_range(args.max_ma20_dev, "max_ma20_dev", min_val=0, max_val=200, min_inclusive=False)
    _validate_range(args.industry_cap, "industry_cap", min_val=1, max_val=20)

    import pandas as pd
    from paper_trading.market_data import MarketDataProvider
    from strategy_lab import strategy_params
    from strategy_lab.indicators import add_rsi
    from strategy_lab.strategies import STRATEGY_BUILDERS

    prof = load_profile()
    style_key = args.style if args.style is not None else prof["style"]
    preset = STYLE_PRESETS.get(style_key, STYLE_PRESETS["balanced"])
    budget = float(args.budget) if args.budget is not None else float(prof["budget_cny"])
    slots = int(args.slots) if args.slots is not None else int(prof["slots"])
    max_price = float(args.max_price) if args.max_price is not None else float(prof["max_price_cny"])
    max_ma20_dev = float(args.max_ma20_dev) if args.max_ma20_dev is not None else float(prof["max_ma20_dev"])
    max_20d_gain = float(args.max_20d_gain) if args.max_20d_gain is not None else float(prof["max_20d_gain"])
    industry_cap = int(args.industry_cap) if args.industry_cap is not None else int(prof["industry_cap"])
    excluded_ind = _parse_csv_list(args.exclude_industries) if args.exclude_industries is not None else list(prof["excluded_industries"])
    preferred_ind = _parse_csv_list(args.prefer_industries) if args.prefer_industries is not None else list(prof["preferred_industries"])
    respect_regime = prof["respect_regime"] if args.respect_regime is None else bool(args.respect_regime)
    stop_loss_pct = float(prof["stop_loss_pct"])

    effective_prof = dict(prof)
    effective_prof.update({"slots": slots, "style": style_key})
    regime = get_market_regime(effective_prof)
    effective_slots = min(slots, regime.get("recommended_max_slots", slots)) if respect_regime else slots
    per_slot_budget = budget / max(1, slots)

    strat_name = preset["strategy"]
    builder = STRATEGY_BUILDERS[strat_name]
    strat_params = strategy_params.TREND_PULLBACK_PARAMS if strat_name == "trend_pullback" else {}

    provider = MarketDataProvider()
    universe = provider.get_mainboard_universe(as_of=None, top_n=args.top_n)

    def eval_one(code: str):
        try:
            df = provider.get_history(code, count=80)
            if df is None or len(df) < 35:
                return None
            en = builder(df, strat_params)
            if en is None or en.empty:
                return None
            if "rsi_14" not in en.columns:
                en = add_rsi(en, 14)
            last = en.iloc[-1]
            prev = en.iloc[-2] if len(en) >= 2 else None
            close = float(last["close"])
            max_lot_cost = budget if slots == 1 else max(per_slot_budget * 1.25, budget * 0.5)
            if close <= 0 or close > max_price or close * 100 > max_lot_cost:
                return None

            ma5 = float(df["close"].tail(5).mean())
            ma20 = float(df["close"].tail(20).mean())
            ma60 = float(df["close"].tail(60).mean()) if len(df) >= 60 else ma20
            dist_ma20_pct = round((close / ma20 - 1.0) * 100.0, 2)
            prev_20d_ret = round((close / float(df.iloc[-21]["close"]) - 1.0) * 100.0, 2) if len(df) >= 21 else 0.0
            rsi = float(last["rsi_14"]) if "rsi_14" in last.index and pd.notna(last["rsi_14"]) else None
            score = float(last.get("score", 0.0))
            edge = max(score, 0.0) - strategy_params.DEFAULT_ROUNDTRIP_COST_BPS / 10000.0

            is_strict_last = bool(last.get("entry", False)) and edge > 0
            is_strict_prev = bool(prev is not None and prev.get("entry", False)) and (
                max(float(prev.get("score", 0.0)), 0.0) - strategy_params.DEFAULT_ROUNDTRIP_COST_BPS / 10000.0 > 0
            )
            if style_key == "oversold":
                is_near = (
                    (not is_strict_last)
                    and (not is_strict_prev)
                    and (-8.0 <= dist_ma20_pct <= -1.5)
                    and (rsi is not None and rsi <= 40.0)
                )
            else:
                is_near = (
                    (not is_strict_last)
                    and (not is_strict_prev)
                    and (close >= ma20)
                    and (0.0 <= dist_ma20_pct <= 4.5)
                    and (ma5 >= ma20)
                    and (ma20 >= ma60 * 0.98)
                    and (rsi is not None and 40.0 <= rsi <= 65.0)
                    and (prev_20d_ret <= max_20d_gain)
                )
            if not (is_strict_last or is_strict_prev or is_near):
                return None

            ts = last["time"]
            sig_date = ts.strftime("%Y-%m-%d") if hasattr(ts, "strftime") else str(ts)[:10]
            lots = max(1, int(math.floor(per_slot_budget / (close * 100))))
            return {
                "code": str(code).zfill(6),
                "signal_date": sig_date,
                "price": round(close, 3),
                "one_lot_cny": round(close * 100, 2),
                "suggested_lots": lots,
                "suggested_cost_cny": round(lots * close * 100, 2),
                "default_stop_loss": round(close * (1.0 - stop_loss_pct / 100.0), 2),
                "ma20": round(ma20, 3),
                "dist_to_ma20_pct": dist_ma20_pct,
                "score": round(score, 6),
                "rsi": None if rsi is None else round(rsi, 2),
                "prev_20d_ret_pct": prev_20d_ret,
                "over_ma20_cap": dist_ma20_pct > max_ma20_dev,
                "chase_warning": (prev_20d_ret > max_20d_gain) or (dist_ma20_pct > max_ma20_dev),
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

    strict_items = [h for h in hits if (h["is_strict_prev"] or h["is_strict_last"]) and not h["chase_warning"]]
    demoted_items = [h for h in hits if (h["is_strict_prev"] or h["is_strict_last"]) and h["chase_warning"]]
    near_items = [h for h in hits if h["is_near"]]

    strict_items.sort(key=lambda x: -x["score"])
    demoted_items.sort(key=lambda x: (x["dist_to_ma20_pct"], -x["score"]))
    near_items.sort(key=lambda x: (x["dist_to_ma20_pct"], -x["score"]))

    strict_pool = strict_items[: max(args.max_buys * 5, 25)]
    demoted_pool = demoted_items[:15]
    near_pool = near_items[:20]

    codes_needed = sorted({h["code"] for h in strict_pool + demoted_pool + near_pool})
    name_map, sector_meta = fetch_names_with_meta(codes_needed)
    unknown_ind_count = 0
    for h in strict_pool + demoted_pool + near_pool:
        info = name_map.get(h["code"], {})
        h["name"] = info.get("name", "")
        h["industry"] = info.get("industry", "未知") or "未知"
        if h["industry"] == "未知":
            unknown_ind_count += 1

    dq_warnings = []
    industry_data_ok = bool(sector_meta.get("sector_ok", True))
    if codes_needed and (not industry_data_ok or unknown_ind_count == len(codes_needed)):
        industry_data_ok = False
        err_hint = f"（{sector_meta.get('sector_error')}）" if sector_meta.get("sector_error") else ""
        filter_note = ""
        if excluded_ind or preferred_ind:
            filter_note = "；排除/偏好行业过滤无法生效，"
        dq_warnings.append(f"行业信息获取失败或全部为“未知”{err_hint}{filter_note}已降级为仅技术面筛选。")
    elif unknown_ind_count > 0:
        dq_warnings.append(f"有 {unknown_ind_count}/{len(codes_needed)} 只候选股行业为“未知”，同行业上限及排除/偏好过滤对其不完全生效。")

    def _demoted_reason(it: dict) -> str:
        reasons = []
        if it.get("dist_to_ma20_pct", 0) > max_ma20_dev:
            reasons.append(f"偏离MA20>{max_ma20_dev:g}%")
        if it.get("prev_20d_ret_pct", 0) > max_20d_gain:
            reasons.append(f"近20日涨幅>{max_20d_gain:g}%")
        return f"{'/'.join(reasons) or '触发防追高阈值'}，防追高降级等回踩"

    def diversify(items, limit, tag=None, tag_fn=None):
        filtered = []
        for it in items:
            ind_lower = it["industry"].lower()
            if excluded_ind and any(ex.lower() in ind_lower for ex in excluded_ind):
                continue
            pref_hit = bool(preferred_ind and any(pf.lower() in ind_lower for pf in preferred_ind))
            item_copy = dict(it)
            item_copy["preferred_match"] = pref_hit
            filtered.append(item_copy)
        filtered.sort(key=lambda x: (not x["preferred_match"],))
        out = []
        ind_counts: dict[str, int] = {}
        for it in filtered:
            ind = it["industry"]
            if ind != "未知" and ind_counts.get(ind, 0) >= max(1, industry_cap):
                continue
            ind_counts[ind] = ind_counts.get(ind, 0) + 1
            clean = {k: v for k, v in it.items() if k not in ("is_strict_prev", "is_strict_last", "is_near", "over_ma20_cap")}
            if tag_fn:
                clean["watch_tag"] = tag_fn(it)
            elif tag:
                clean["watch_tag"] = tag
            out.append(clean)
            if len(out) >= limit:
                break
        return out

    strict_out = diversify(strict_pool, args.max_buys)
    demoted_out = diversify(demoted_pool, 5, tag_fn=_demoted_reason)
    near_out = diversify(near_pool, 5)

    if effective_slots == 0:
        action_advice = "当前大盘红灯，建议开仓数为 0；以下候选池仅供观察学习，不建议新开仓。"
    else:
        action_advice = f"当前建议最多开仓 {effective_slots} 只，请先对候选股运行 diagnose 做财报与事件排雷后再决定是否加入观察池。"

    plan_dict = {
        "total_budget_cny": budget,
        "base_slots": slots,
        "recommended_open_slots_now": effective_slots,
        "target_per_stock_cny": round(per_slot_budget, 2),
        "industry_cap_per_sector": industry_cap,
        "excluded_industries": excluded_ind,
        "preferred_industries": preferred_ind,
        "max_price_cny": max_price,
        "stop_loss_pct": stop_loss_pct,
        "anti_chase_20d_threshold_pct": max_20d_gain,
        "anti_chase_ma20_dev_cap_pct": max_ma20_dev,
        "anti_chase_rule_reminder": f"偏离 MA20 超过 {max_ma20_dev:g}% 或近20日涨幅超 {max_20d_gain:g}% 或次日高开超 3% 一律不追，优先看回踩支撑区间",
    }

    output = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "profile_configured": prof["configured"],
        "action_advice": action_advice,
        "data_quality": {
            "status": "degraded" if dq_warnings else "ok",
            "industry_data_ok": industry_data_ok,
            "sector_sources": sector_meta.get("sector_sources", []),
            "sector_fallback_note": sector_meta.get("fallback_note"),
            "sector_error": sector_meta.get("sector_error"),
            "unknown_industry_candidates": unknown_ind_count,
            "warnings": dq_warnings,
        },
        "active_strategy": {
            "style": style_key,
            "style_label": preset["label"],
            "strategy_function": strat_name,
            "description": preset["description"],
        },
        "scanned_universe": len(universe),
        "market_regime": regime,
        "portfolio_plan": plan_dict,
        "smallcap_plan": plan_dict,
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


def check_stop_loss_cooldown(
    records: list,
    code: str,
    cooldown_trading_days: int = 5,
    stop_loss_pct: float = 7.0,
) -> dict | None:
    """Flag if a stock was closed at a stop-loss within the last N trading days."""
    code = _clean_code(code)
    loss_threshold = -(abs(stop_loss_pct) * 0.85)
    for r in reversed(records):
        if _clean_code(r.get("code", "")) != code:
            continue
        if r.get("status") != "closed" or not r.get("exit_date"):
            continue
        exit_note = str(r.get("exit_note", ""))
        ret_pct = r.get("realized_return_pct")
        is_stop_loss = ("止损" in exit_note) or (ret_pct is not None and ret_pct <= loss_threshold)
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
                    "warning": f"该股于 {r['exit_date']} 止损离场（距今 {elapsed} 个交易日），处于{cooldown_trading_days}个交易日冷静期内，暂勿急于二次介入。",
                }
    return None


def cmd_log_add(args):
    code = _validate_code(args.code)
    _validate_range(args.lots, "lots", min_val=1, max_val=100000)
    _validate_range(args.price, "price", min_val=0, max_val=10000, min_inclusive=False)
    _validate_range(args.stop_loss, "stop_loss", min_val=0, max_val=10000, min_inclusive=False)
    _validate_range(args.target_price, "target_price", min_val=0, max_val=10000, min_inclusive=False)

    prof = load_profile()
    records = load_journal()
    cooldown_days = int(prof.get("cooldown_trading_days", 5))
    stop_loss_pct = float(prof.get("stop_loss_pct", 7.0))
    cooldown = check_stop_loss_cooldown(
        records,
        code,
        cooldown_trading_days=cooldown_days,
        stop_loss_pct=stop_loss_pct,
    )
    price = args.price
    if price is None:
        q = run_py(DATA_DIR / "scripts" / "fetch_realtime.py", ["--quote", code, "--json"], DATA_DIR, 30)
        if q.get("ok") and isinstance(q.get("data"), dict):
            price = q["data"].get("最新价") or q["data"].get("price")
    entry_price = float(price) if price is not None else None
    stop_loss = args.stop_loss
    if stop_loss is None and entry_price is not None:
        stop_loss = round(entry_price * (1.0 - stop_loss_pct / 100.0), 2)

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
    if args.id is None and not (args.code and str(args.code).strip()):
        _fail("请至少提供 --id 或 --code 参数之一")
    if args.id is not None:
        _validate_range(args.id, "id", min_val=1)
    target_code = _validate_code(args.code) if args.code else None
    _validate_range(args.price, "price", min_val=0, max_val=10000, min_inclusive=False)

    records = load_journal()
    target = None
    for r in records:
        if (args.id is not None and r.get("id") == args.id) or (target_code and _clean_code(r.get("code")) == target_code and r.get("status") == "watching"):
            target = r
            break
    if not target:
        _fail("未找到对应的观察中记录", code=1)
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
        lots = target.get("lots", 1)
        buy_amt = target["entry_price"] * 100 * lots
        sell_amt = target["exit_price"] * 100 * lots
        gross_ret = round((target["exit_price"] / target["entry_price"] - 1) * 100, 2)
        gross_pnl = round((target["exit_price"] - target["entry_price"]) * 100 * lots, 2)
        prof = load_profile()
        fees = calc_roundtrip_fees(buy_amt, sell_amt, prof["fee_config"])
        net_pnl = round(gross_pnl - fees["total_fee_cny"], 2)
        net_ret = round(net_pnl / buy_amt * 100, 2) if buy_amt else 0.0
        target["realized_return_pct"] = gross_ret
        target["realized_pnl_cny"] = gross_pnl
        target["realized_gross_return_pct"] = gross_ret
        target["realized_gross_pnl_cny"] = gross_pnl
        target["estimated_fee_cny"] = fees["total_fee_cny"]
        target["realized_net_pnl_cny"] = net_pnl
        target["realized_net_return_pct"] = net_ret
    save_journal(records)
    print(json.dumps({"ok": True, "closed": target}, ensure_ascii=False, indent=2))


def cmd_log_review(_args):
    prof = load_profile()
    fee_cfg = prof["fee_config"]
    stop_loss_pct = float(prof["stop_loss_pct"])
    trailing_trigger = float(prof["trailing_trigger_pct"])
    trailing_dd = float(prof["trailing_drawdown_pct"])
    records = load_journal()
    if not records:
        print(json.dumps({
            "ok": True,
            "message": "观察账本为空",
            "profile_configured": prof["configured"],
            "active_profile_summary": {
                "budget_cny": prof["budget_cny"],
                "slots": prof["slots"],
                "style": prof["style"],
                "style_label": prof["style_label"],
                "stop_loss_pct": stop_loss_pct,
                "fee_config": fee_cfg,
            },
            "market_regime": get_market_regime(prof),
            "records": [],
        }, ensure_ascii=False, indent=2))
        return

    import pandas as pd
    from paper_trading.market_data import MarketDataProvider
    from strategy_lab import strategy_params
    from strategy_lab.strategies import STRATEGY_BUILDERS

    strat_name = prof["strategy"]
    builder = STRATEGY_BUILDERS.get(strat_name, STRATEGY_BUILDERS["trend_pullback"])
    strat_params = strategy_params.TREND_PULLBACK_PARAMS if strat_name == "trend_pullback" else {}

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
            fees = calc_roundtrip_fees(buy_amt, sell_amt, fee_cfg)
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
                en = builder(df, strat_params)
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
                fees = calc_roundtrip_fees(buy_amt, sell_amt, fee_cfg)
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

                stop_loss = r.get("stop_loss") or round(ep * (1.0 - stop_loss_pct / 100.0), 2)
                if cur <= stop_loss:
                    item["action_signal"] = f"触发-{stop_loss_pct:g}%硬止损线(<= {stop_loss})，建议果断离场"
                elif max_gain_pct is not None and max_gain_pct >= trailing_trigger and pullback_from_peak_pct is not None and pullback_from_peak_pct <= -trailing_dd:
                    item["action_signal"] = f"触发移动止盈(最高+{max_gain_pct}%后回撤{pullback_from_peak_pct}%)，建议锁利"
                elif strategy_exit:
                    item["action_signal"] = f"触发策略离场信号({prof['style_label']})，建议果断离场"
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
        "fee_assumption": fee_cfg,
    }
    print(json.dumps({
        "ok": True,
        "profile_configured": prof["configured"],
        "market_regime": get_market_regime(prof),
        "summary": summary,
        "records": reviewed,
    }, ensure_ascii=False, indent=2))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="A-Share Assistant Unified CLI v3.5")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("profile-show", help="查看当前个人策略档案、可选风格与首次引导问题")

    p_pset = sub.add_parser("profile-set", help="设置并保存专属个人策略档案（config/user_profile.json）")
    p_pset.add_argument("--budget", type=float, default=None, help="可用总资金（元）")
    p_pset.add_argument("--slots", type=int, default=None, help="期望分仓数")
    p_pset.add_argument("--style", choices=list(STYLE_PRESETS.keys()), default=None, help="策略风格")
    p_pset.add_argument("--max-price", type=float, default=None, help="单股最高股价上限（元）")
    p_pset.add_argument("--stop-loss-pct", type=float, default=None, help="硬止损百分比")
    p_pset.add_argument("--trailing-trigger-pct", type=float, default=None, help="移动止盈触发浮盈百分比")
    p_pset.add_argument("--trailing-drawdown-pct", type=float, default=None, help="移动止盈回撤百分比")
    p_pset.add_argument("--cooldown-days", type=int, default=None, help="止损后冷静期交易日数")
    p_pset.add_argument("--max-ma20-dev", type=float, default=None, help="偏离MA20防追高上限百分比")
    p_pset.add_argument("--max-20d-gain", type=float, default=None, help="近20日涨幅预警上限百分比")
    p_pset.add_argument("--industry-cap", type=int, default=None, help="同行业最多入选只数")
    p_pset.add_argument("--exclude-industries", type=str, default=None, help="排除行业（逗号分隔）")
    p_pset.add_argument("--prefer-industries", type=str, default=None, help="偏好行业（逗号分隔）")
    p_pset.add_argument("--commission-rate", type=float, default=None, help="单边佣金率（如 0.00025）")
    p_pset.add_argument("--commission-min", type=float, default=None, help="单边最低佣金（免五填 0）")
    p_pset.add_argument("--respect-regime", dest="respect_regime", action="store_true", default=None)
    p_pset.add_argument("--no-regime", dest="respect_regime", action="store_false")

    sub.add_parser("market", help="大盘三档红黄绿灯、指数与热门板块")

    p_diag = sub.add_parser("diagnose", help="单股全面诊断、近4期财报与排雷取数")
    p_diag.add_argument("code", help="6位A股代码，如 000001")
    p_diag.add_argument("--news-days", type=int, default=14)

    p_scan = sub.add_parser("scan", help="按个人策略档案扫描主板高流动性股票（支持命令行覆盖）")
    p_scan.add_argument("--top-n", type=int, default=350)
    p_scan.add_argument("--max-buys", type=int, default=5)
    p_scan.add_argument("--style", choices=list(STYLE_PRESETS.keys()), default=None)
    p_scan.add_argument("--budget", type=float, default=None)
    p_scan.add_argument("--slots", type=int, default=None)
    p_scan.add_argument("--max-price", type=float, default=None)
    p_scan.add_argument("--max-20d-gain", type=float, default=None)
    p_scan.add_argument("--max-ma20-dev", type=float, default=None, help="严格买点允许偏离MA20的最大百分比")
    p_scan.add_argument("--industry-cap", type=int, default=None)
    p_scan.add_argument("--exclude-industries", type=str, default=None)
    p_scan.add_argument("--prefer-industries", type=str, default=None)
    p_scan.add_argument("--no-regime", dest="respect_regime", action="store_false", default=None)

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
        "profile-show": cmd_profile_show,
        "profile-set": cmd_profile_set,
        "market": cmd_market,
        "diagnose": cmd_diagnose,
        "scan": cmd_scan,
        "log-add": cmd_log_add,
        "log-close": cmd_log_close,
        "log-review": cmd_log_review,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
