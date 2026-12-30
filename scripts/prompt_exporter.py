#!/usr/bin/env python3
"""
Universal Copy-Paste Prompt Exporter for A-Share Assistant v3.6.
Includes a non-destructive onboarding wizard (`config/user_profile.json`),
timeout-safe subprocess execution, strict NaN/Inf input validation,
and full paper-trading journal CRUD (add / update / close / delete / review).
Works with ANY AI (Kimi, DeepSeek, Doubao, Qwen, Yuanbao, ChatGPT, Claude, Gemini, etc.).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CLI_PATH = Path(__file__).resolve().parent / "assistant_cli.py"
PROFILE_FILE = BASE_DIR / "config" / "user_profile.json"
JOURNAL_FILE = BASE_DIR / "journal" / "observation_log.json"
EXPORTS_DIR = BASE_DIR / "exports"
PYTHON_EXE = Path(sys.executable)

STYLE_MENU = [
    ("1", "conservative", "保守低波型", "低波动蓄势突破，止损5%，严控追高"),
    ("2", "balanced", "稳健趋势型", "上升趋势回踩买点，止损7%，平衡胜率"),
    ("3", "oversold", "超跌低吸型", "急跌反弹低吸，红灯期允许1仓试错"),
    ("4", "momentum", "波段动量型", "均线多头放量突破，止损8%，弹性更高"),
    ("5", "rotation", "强势轮动型", "短期动量与波动可控轮动，快进快出"),
    ("6", "leader", "激进龙头型", "主板趋势龙头突破，止损9%，高波动高弹性"),
]


def load_active_profile() -> dict:
    if PROFILE_FILE.exists():
        try:
            raw = PROFILE_FILE.read_text(encoding="utf-8").strip()
            if raw:
                data = json.loads(raw)
                return data if isinstance(data, dict) else {"configured": False}
        except Exception:
            pass
    return {"configured": False}


def run_cli(cli_args: list[str], timeout: int = 180) -> tuple[bool, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        proc = subprocess.run(
            [str(PYTHON_EXE), str(CLI_PATH)] + cli_args,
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
            return True, out
        return False, out or err or f"CLI 退出码 {proc.returncode}"
    except subprocess.TimeoutExpired:
        return False, f"本地脚本执行超时（>{timeout}s），请稍后重试或检查网络。"
    except OSError as exc:
        return False, f"无法启动本地脚本：{exc}"


def copy_file_to_clipboard_utf8(file_path: Path) -> bool:
    """Copy UTF-8 text file to system clipboard on Windows, macOS, or Linux."""
    if os.name == "nt":
        escaped = str(file_path).replace("'", "''")
        ps_cmd = (
            f"Set-Clipboard -Value ([IO.File]::ReadAllText('{escaped}', "
            "[Text.UTF8Encoding]::new($false)))"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=15,
            )
            return proc.returncode == 0
        except Exception:
            return False

    try:
        content = file_path.read_text(encoding="utf-8")
    except Exception:
        return False

    if sys.platform == "darwin" and shutil.which("pbcopy"):
        try:
            proc = subprocess.run(["pbcopy"], input=content, text=True, encoding="utf-8", timeout=10)
            return proc.returncode == 0
        except Exception:
            return False

    for cmd in (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    ):
        if shutil.which(cmd[0]):
            try:
                proc = subprocess.run(cmd, input=content, text=True, encoding="utf-8", timeout=10)
                if proc.returncode == 0:
                    return True
            except Exception:
                continue
    return False


def _compact_json_text(json_text: str) -> str:
    """Minify valid JSON while keeping UTF-8 Chinese text intact to avoid web-AI input truncation."""
    try:
        parsed = json.loads(json_text)
        return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except Exception:
        return json_text


def _build_output_instructions(task_kind: str) -> str:
    if task_kind == "market":
        return (
            "- 输出要求：请务必检查 JSON 顶层 data_quality.warnings（若 hot_sectors_stale=true，必须明确说明热门板块来自旧快照，不要当作实时盘面热点）；"
            "再用通俗中文分4块输出："
            "1. 今日大盘红黄绿灯结论（严格以 market_regime 为准，列明收盘/MA20/MA60/5日斜率/recommended_max_slots）；"
            "2. 四大指数表现对比（引用 indices 实时快照）；"
            "3. 热门板块解读（若 stale=true 请如实说明并用联网搜索补全当日盘面主线）；"
            "4. 今日仓位与操作建议（明确是否建议继续运行菜单 [2] 扫描候选股）。"
            "无数据如实说明，不要编造。结尾附客观免责声明（仅供学习与模拟观察，不构成投资建议）。"
        )
    if task_kind == "scan":
        return (
            "- 输出要求：请务必检查 JSON 顶层 data_quality.warnings 与 action_advice；"
            "大盘红黄绿灯必须严格以 market_regime 为准（红灯且 recommended_max_slots=0 时明确提示暂不开仓 0 手，以下候选池仅作观察学习）；"
            "再用通俗中文分4块输出（避免同一批股票在多块中重复罗列）："
            "1. 大盘红黄绿灯与总体仓位结论（引用 market_regime 与 portfolio_plan）；"
            "2. strict_buy_candidates 联网排雷与优选排名（逐只核查扣非净利/质押/重大利空，触发一票否决直接剔除；每只严格引用 JSON 中 price、dist_to_ma20_pct、prev_20d_ret_pct、suggested_lots、suggested_cost_cny、default_stop_loss）；"
            "3. 防追高降级池（pullback_watch_demoted）与临近蓄势观察池（near_signal_watchlist）简评（两池均须覆盖，说明各自观察条件）；"
            "4. 下一步建议（明确列出最值得先运行菜单 [3] diagnose <6位代码> 做近 4 期财报 + 90 天解禁深度核验的 Top 1–2 只股票）。"
            "无数据如实说明，不要编造。结尾附客观免责声明（仅供学习与模拟观察，不构成投资建议）。"
        )
    if task_kind == "log_review":
        return (
            "- 输出要求：请务必检查 JSON 顶层 data_quality.warnings 与 market_regime；"
            "再用通俗中文分4块输出："
            "1. 账本总体复盘（引用 summary 毛/净收益、预估费用、胜率与当前大盘灯色）；"
            "2. 观察中持仓逐只体检（严格按 硬止损 > 移动止盈 > 目标价 > 策略离场信号 > 继续观察 优先级给出明确动作，若支持联网搜索请顺便核查最新公告/风险）；"
            "3. 已平仓记录与止损冷静期复盘；"
            "4. 后续风控与操作提醒（如需平仓/修改/删除误记请提示运行菜单 [6]/[7]）。"
            "无数据如实说明，不要编造。结尾附客观免责声明（仅供学习与模拟观察，不构成投资建议）。"
        )
    # Default: single-stock diagnose
    return (
        "- 输出要求：请务必检查 JSON 顶层 data_quality.warnings（如 stale 快照或行业/新闻源降级，必须如实说明）；"
        "再用通俗中文分4块输出（1.一句话结论含红黄绿灯/建议手数/金额/参考止损价；2.财报与排雷体检；3.技术面与位置；4.逻辑与催化）。"
        "大盘红黄绿灯必须严格以 JSON 中 market_regime 为准（红灯且 recommended_max_slots=0 时明确提示暂不开仓；若 JSON 缺失 market_regime，必须标注「未知/待核验」，严禁用个股均线代替大盘红黄绿灯）。"
        "防追高指标（ma20_dev_pct、gain_20d_pct）、单仓预算/手数（slot_budget_cny、base_slot_lots、regime_adjusted_lots）及参考止损价（reference_stop_loss_price）直接以 JSON 中 summary_flags 精确计算值为准；"
        "若缺少 20 日数据则标注待核验，严禁用 10 日窗口数据硬算近 20 日涨幅。"
        "若支持联网搜索，请顺便补全最新舆情、行业催化和大股东质押情况；无数据如实说明，不要编造。"
        "结尾附客观免责声明（仅供学习与模拟观察，不构成投资建议）。"
    )


def _build_rules_summary(task_kind: str = "diagnose") -> str:
    p = load_active_profile()
    configured = bool(p.get("configured"))
    budget = p.get("budget_cny", 15000)
    slots = p.get("slots", 3)
    style_label = p.get("style_label", "稳健趋势型")
    max_price = p.get("max_price_cny", 50)
    sl = p.get("stop_loss_pct", 7)
    tt = p.get("trailing_trigger_pct", 15)
    td = p.get("trailing_drawdown_pct", 8)
    ma_dev = p.get("max_ma20_dev", 8)
    max_20d = p.get("max_20d_gain", 40)
    cd = p.get("cooldown_trading_days", 5)
    ind_cap = p.get("industry_cap", 1)
    respect_regime = p.get("respect_regime", True)
    ex_ind = "、".join(p.get("excluded_industries") or []) or "无"
    pf_ind = "、".join(p.get("preferred_industries") or []) or "无"
    fee = p.get("fee_config") if isinstance(p.get("fee_config"), dict) else {}
    comm_min = fee.get("commission_min_cny", 5.0)
    fee_str = "免五" if comm_min == 0 else f"单边最低{comm_min:g}元"
    regime_str = (
        "启用（绿灯>=MA20按基础仓位；黄灯<MA20但守住MA60且MA20未下行减半防守；红灯按风格防守/空仓）"
        if respect_regime
        else "已关闭（不因大盘红黄绿灯自动收紧仓位）"
    )
    notice = (
        ""
        if configured
        else "注意：当前用户尚未定制个人策略档案（configured=false），以下仅为临时参考默认参数；请在回答开头提醒用户可根据自身资金与风险偏好先配置专属档案（运行菜单 [8]），不要把默认预算或策略当作用户的真实配置。\n"
    )
    header = "我的专属策略档案（A股分析风控 v3.6）：\n" if configured else "临时默认参考参数（A股分析风控 v3.6）：\n"

    return (
        f"{notice}"
        f"{header}"
        f"- 资金与仓位：总预算 {budget:g} 元、基础 {slots} 仓、单股最高价 {max_price:g} 元、同行业最多 {ind_cap} 只。\n"
        f"- 策略风格：{style_label}（排除行业：{ex_ind}；偏好行业：{pf_ind}）。\n"
        f"- 沪深300三档红黄绿灯：{regime_str}。\n"
        f"- 防追高与风险红线：偏离MA20超过 {ma_dev:g}%、近20日涨幅超 {max_20d:g}% 或次日高开超 3% 一律不追；扣非净利为负、归母净利同比暴跌>=30%、未来90天大额解禁>10%、大股东高质押(>=50%)或ST/退市风险一票否决。\n"
        f"- 离场与费用：-{sl:g}%硬止损 > 移动止盈(最高浮盈>={tt:g}%且回撤>={td:g}%) > 到达目标价 > 策略离场信号；止损后 {cd} 个交易日冷静期；佣金口径：{fee_str}。\n"
        f"{_build_output_instructions(task_kind)}"
    )


def build_prompt(task_label: str, json_text: str, task_kind: str = "diagnose") -> str:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    compact = _compact_json_text(json_text)
    return (
        f"请你作为我的 A 股专属分析助手，基于以下本地脚本刚刚抓取的真实数据（{ts}），"
        f"完成【{task_label}】。\n\n"
        f"{_build_rules_summary(task_kind=task_kind)}\n\n"
        f"以下是本地脚本输出的实时 JSON 数据：\n"
        f"```json\n{compact}\n```\n"
    )


def save_and_notify(
    task_slug: str,
    task_label: str,
    json_text: str,
    no_clipboard: bool = False,
    task_kind: str = "diagnose",
) -> Path:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", task_slug).strip("_") or "export"
    out_path = EXPORTS_DIR / f"{safe_slug}_{ts}.txt"
    prompt = build_prompt(task_label, json_text, task_kind=task_kind)
    out_path.write_text(prompt, encoding="utf-8")

    print("\n" + "=" * 56)
    print(f"[完成] 提示词已保存至：{out_path}")
    if not no_clipboard and copy_file_to_clipboard_utf8(out_path):
        print("[已复制] 已自动复制到剪贴板！")
        print("下一步：打开 Kimi / DeepSeek / 豆包 / 通义千问 / ChatGPT / Gemini，")
        print("按 Ctrl+V 粘贴发送（建议顺手打开 AI 的『联网搜索』开关）。")
    else:
        print("你可以直接打开上面的 txt 文件，全选复制后粘贴给任意 AI。")
    print("=" * 56 + "\n")
    return out_path


def do_market(no_clipboard: bool = False) -> int:
    print("正在抓取沪深300红黄绿灯、四大指数与热门板块...")
    ok, data = run_cli(["market"])
    if not ok:
        print(f"[失败] {data}")
        return 1
    save_and_notify("market", "今日大盘红黄绿灯与热门板块分析", data, no_clipboard=no_clipboard, task_kind="market")
    return 0


def do_scan(
    budget: float | None = None,
    slots: int | None = None,
    max_price: float | None = None,
    top_n: int = 350,
    style: str | None = None,
    max_buys: int | None = None,
    no_regime: bool = False,
    no_clipboard: bool = False,
) -> int:
    cli_args = ["scan", f"--top-n={top_n}"]
    if budget is not None:
        cli_args.append(f"--budget={budget}")
    if slots is not None:
        cli_args.append(f"--slots={slots}")
    if max_price is not None:
        cli_args.append(f"--max-price={max_price}")
    if style is not None:
        cli_args.append(f"--style={style}")
    if max_buys is not None:
        cli_args.append(f"--max-buys={max_buys}")
    if no_regime:
        cli_args.append("--no-regime")
    print(f"正在按你的专属策略档案扫描主板前 {top_n} 只流动性股票...")
    ok, data = run_cli(cli_args, timeout=300)
    if not ok:
        print(f"[失败] {data}")
        return 1
    save_and_notify("scan", "个人专属策略候选股扫描与分析", data, no_clipboard=no_clipboard, task_kind="scan")
    return 0


def do_diagnose(code: str, no_clipboard: bool = False) -> int:
    code = code.strip()
    print(f"正在抓取 {code} 的近4期财报、技术指标、解禁与增减持数据...")
    ok, data = run_cli(["diagnose", "--", code])
    if not ok:
        print(f"[失败] {data}")
        return 1
    save_and_notify(f"diagnose_{code}", f"个股 {code} 全面诊断与财报排雷", data, no_clipboard=no_clipboard, task_kind="diagnose")
    return 0


def do_log_review(no_clipboard: bool = False) -> int:
    print("正在复盘本地模拟观察账本...")
    ok, data = run_cli(["log-review"])
    if not ok:
        print(f"[失败] {data}")
        return 1
    save_and_notify("log_review", "模拟观察账本复盘与止损/止盈检查", data, no_clipboard=no_clipboard, task_kind="log_review")
    return 0


def _parse_float(raw: str, default: float, label: str, min_val: float = 0.01, max_val: float = 1e10) -> float:
    cleaned = raw.strip().replace(",", "").replace(" ", "")
    if not cleaned:
        return default
    multiplier = 1.0
    for unit in ("万元", "万", "w", "W"):
        if cleaned.endswith(unit):
            multiplier = 10000.0
            cleaned = cleaned[: -len(unit)]
            break
    cleaned = cleaned.rstrip("元%").strip()
    if not cleaned:
        return default
    try:
        val = float(cleaned) * multiplier
        if not math.isfinite(val) or val < min_val or val > max_val:
            raise ValueError
        return val
    except ValueError:
        print(f"[提示] {label} 输入无效（{raw}），已使用默认值 {default:g}。")
        return default


def _parse_int(raw: str, default: int, label: str, min_val: int = 1, max_val: int = 100000) -> int:
    cleaned = raw.strip().rstrip("手仓只天").strip()
    if not cleaned:
        return default
    try:
        val = int(cleaned)
        if val < min_val or val > max_val:
            raise ValueError
        return val
    except ValueError:
        print(f"[提示] {label} 输入无效（{raw}），已使用默认值 {default}。")
        return default


def _list_all_records() -> list[dict]:
    if not JOURNAL_FILE.exists():
        return []
    try:
        records = json.loads(JOURNAL_FILE.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            return []
        return [r for r in records if isinstance(r, dict)]
    except Exception:
        return []


def _list_watching_records() -> list[dict]:
    return [r for r in _list_all_records() if r.get("status") == "watching"]


def run_profile_wizard() -> bool:
    cur = load_active_profile()
    is_edit = bool(cur.get("configured"))
    def_budget = float(cur.get("budget_cny", 20000.0))
    def_style = cur.get("style", "balanced") if is_edit else "balanced"
    def_ex = ",".join(cur.get("excluded_industries") or [])
    def_pf = ",".join(cur.get("preferred_industries") or [])
    cur_fee = cur.get("fee_config") if isinstance(cur.get("fee_config"), dict) else {}
    def_comm_min = float(cur_fee.get("commission_min_cny", 5.0))
    style_idx_map = {key: idx for idx, key, _, _ in STYLE_MENU}
    def_style_idx = style_idx_map.get(def_style, "2")

    print("\n" + "=" * 58)
    print(" 定制 / 更新你的专属 A 股策略档案（直接回车保留当前值）")
    print("=" * 58)
    try:
        b_raw = input(f"1) 可用总资金（元，直接回车保留 {def_budget:g}）：")
        budget = _parse_float(b_raw, def_budget, "总资金", min_val=1000.0, max_val=1e10)
        auto_slots = int(cur.get("slots", 3)) if (is_edit and not b_raw.strip()) else (3 if budget <= 20000 else (4 if budget <= 60000 else (5 if budget <= 200000 else 6)))
        s_raw = input(f"2) 期望分仓数（1-20，直接回车保留 {auto_slots} 仓）：")
        slots = _parse_int(s_raw, auto_slots, "分仓数", min_val=1, max_val=20)

        print("3) 请选择你的策略风格：")
        for idx, _, label, desc in STYLE_MENU:
            print(f"   [{idx}] {label} - {desc}")
        st_raw = input(f"请输入风格序号（直接回车保留 [{def_style_idx}]）：").strip()
        style_map = {idx: key for idx, key, _, _ in STYLE_MENU}
        style_key = style_map.get(st_raw, def_style)

        auto_max_price = float(cur.get("max_price_cny", 50.0)) if (is_edit and not b_raw.strip() and not s_raw.strip()) else round(min(300.0, max(20.0, (budget / max(1, slots)) / 100.0)), 0)
        p_raw = input(f"4) 单股最高股价上限（元，直接回车保留 {auto_max_price:g} 元）：")
        max_price = _parse_float(p_raw, auto_max_price, "最高股价", min_val=1.0, max_val=10000.0)

        sl_hint = f"保留当前 {cur.get('stop_loss_pct', 7):g}%" if (is_edit and style_key == def_style) else "按所选风格默认"
        sl_raw = input(f"5) 可接受的单笔最大止损%（直接回车{sl_hint}）：").strip()
        ex_raw = input(f"6) 想排除的行业（逗号分隔；当前「{def_ex or '无'}」，回车保留，输入 - 清空）：").strip()
        pf_raw = input(f"7) 偏好的行业（逗号分隔；当前「{def_pf or '无'}」，回车保留，输入 - 清空）：").strip()
        m5_hint = "y" if def_comm_min == 0 else "n"
        m5_raw = input(f"8) 你的券商账户是否免五？（y/n，直接回车保留 {m5_hint}）：").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print("\n已取消策略配置。")
        return False

    comm_min = def_comm_min
    if m5_raw in ("y", "yes", "是", "1"):
        comm_min = 0.0
    elif m5_raw in ("n", "no", "否", "0"):
        comm_min = 5.0

    cli_args = [
        "profile-set",
        f"--budget={budget}",
        f"--slots={slots}",
        f"--style={style_key}",
        f"--max-price={max_price}",
        f"--commission-min={comm_min}",
    ]
    if ex_raw == "-":
        cli_args.append("--exclude-industries=")
    elif ex_raw:
        cli_args.append(f"--exclude-industries={ex_raw}")
    if pf_raw == "-":
        cli_args.append("--prefer-industries=")
    elif pf_raw:
        cli_args.append(f"--prefer-industries={pf_raw}")
    if sl_raw:
        sl_val = _parse_float(sl_raw, -1.0, "止损%", min_val=0.5, max_val=99.0)
        if sl_val > 0:
            cli_args.append(f"--stop-loss-pct={sl_val}")

    ok, out = run_cli(cli_args)
    if ok:
        print("\n[已保存] 你的专属策略档案已写入 config/user_profile.json！之后随时选 [8] 可修改。\n")
        return True
    print(f"\n[保存失败] {out}\n")
    return False


def run_interactive() -> int:
    prof = load_active_profile()
    if not prof.get("configured"):
        run_profile_wizard()

    while True:
        prof = load_active_profile()
        summary = (
            f"{prof.get('budget_cny', 15000):g}元 / {prof.get('slots', 3)}仓 / "
            f"{prof.get('style_label', '未配置')} / 止损-{prof.get('stop_loss_pct', 7):g}%"
            if prof.get("configured") else "未配置（建议先选 [8] 设置）"
        )
        print("\n" + "=" * 58)
        print(" A股专属分析助手 (v3.6) - 通用 AI 模式")
        print(f" 当前档案：{summary}")
        print("=" * 58)
        print(" [1] 查看今日大盘红黄绿灯与热门板块（生成提示词）")
        print(" [2] 按我的专属策略扫描候选股（生成提示词）")
        print(" [3] 诊断排雷单只股票（输入6位代码，生成提示词）")
        print(" [4] 复盘我的模拟观察账本（生成提示词）")
        print(" [5] 添加股票到模拟观察账本（直接写入本地）")
        print(" [6] 平仓结清模拟观察账本中的股票（直接更新本地）")
        print(" [7] 修改 / 删除观察账本中的记录（误记修正）")
        print(" [8] 查看 / 重新配置我的专属策略档案")
        print(" [0] 退出")
        try:
            choice = input("\n请输入序号并回车：").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n已退出。")
            return 0

        if choice == "0":
            return 0
        if choice == "1":
            do_market()
        elif choice == "2":
            do_scan()
        elif choice == "3":
            try:
                code = input("请输入 6 位 A 股代码（如 000001）：").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n已取消。")
                continue
            if code:
                do_diagnose(code)
        elif choice == "4":
            do_log_review()
        elif choice == "5":
            try:
                code = input("请输入 6 位股票代码：").strip()
                name = input("请输入股票名称：").strip()
                price_raw = input("买入参考价（留空自动抓取最新价）：").strip()
                lots_raw = input("手数（默认 1）：")
                sl_raw = input("自定义止损价（留空按个人止损%计算）：").strip()
                tp_raw = input("目标止盈价（可选，留空跳过）：").strip()
                reason = input("简短理由（可选）：").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n已取消。")
                continue
            lots = _parse_int(lots_raw, 1, "手数")
            if code and name:
                cli_args = ["log-add", f"--lots={lots}"]
                if price_raw:
                    price_val = _parse_float(price_raw, 0.0, "买入价", min_val=0.01, max_val=10000.0)
                    if price_val > 0:
                        cli_args.append(f"--price={price_val}")
                if sl_raw:
                    sl_val = _parse_float(sl_raw, 0.0, "止损价", min_val=0.01, max_val=10000.0)
                    if sl_val > 0:
                        cli_args.append(f"--stop-loss={sl_val}")
                if tp_raw:
                    tp_val = _parse_float(tp_raw, 0.0, "目标价", min_val=0.01, max_val=10000.0)
                    if tp_val > 0:
                        cli_args.append(f"--target-price={tp_val}")
                if reason:
                    cli_args.append(f"--reason={reason}")
                cli_args += ["--", code, name]
                ok, out = run_cli(cli_args)
                print(out if ok else f"[失败] {out}")
        elif choice == "6":
            watching = _list_watching_records()
            if watching:
                print("\n当前观察中的记录：")
                for w in watching:
                    print(f"  [ID={w.get('id')}] {w.get('code')} {w.get('name')} 买入={w.get('entry_price')} 手数={w.get('lots')}")
            try:
                key = input("请输入要平仓的记录 ID 或 6 位股票代码：").strip()
                price_raw = input("平仓价（留空自动抓取最新价）：").strip()
                note = input("离场原因（可选，填『止损』将纳入冷静期）：").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n已取消。")
                continue
            if key:
                cli_args = ["log-close"]
                if key.isdigit() and len(key) < 6:
                    cli_args.append(f"--id={key}")
                else:
                    cli_args.append(f"--code={key}")
                if price_raw:
                    price_val = _parse_float(price_raw, 0.0, "平仓价", min_val=0.01, max_val=10000.0)
                    if price_val > 0:
                        cli_args.append(f"--price={price_val}")
                if note:
                    cli_args.append(f"--note={note}")
                ok, out = run_cli(cli_args)
                print(out if ok else f"[失败] {out}")
        elif choice == "7":
            all_recs = _list_all_records()
            if all_recs:
                print("\n当前账本全部记录：")
                for r in all_recs:
                    print(f"  [ID={r.get('id')}] {r.get('status')} {r.get('code')} {r.get('name')} 买入={r.get('entry_price')} 手数={r.get('lots')}")
            else:
                print("\n当前账本为空。")
            try:
                action = input("请选择 [u] 修改观察中记录 / [d] 删除误记记录：").strip().lower()
                rec_id = input("请输入记录 ID：").strip()
                if not rec_id.isdigit():
                    print("无效的记录 ID。")
                    continue
                if action == "d":
                    ok, out = run_cli(["log-delete", f"--id={rec_id}"])
                    print(out if ok else f"[失败] {out}")
                elif action == "u":
                    sl_raw = input("新止损价（留空不改）：").strip()
                    tp_raw = input("新目标价（留空不改）：").strip()
                    lots_raw = input("新手数（留空不改）：").strip()
                    reason_raw = input("新理由备注（留空不改）：").strip()
                    cli_args = ["log-update", f"--id={rec_id}"]
                    if sl_raw:
                        sl_val = _parse_float(sl_raw, 0.0, "新止损价", min_val=0.01, max_val=10000.0)
                        if sl_val > 0:
                            cli_args.append(f"--stop-loss={sl_val}")
                    if tp_raw:
                        tp_val = _parse_float(tp_raw, 0.0, "新目标价", min_val=0.01, max_val=10000.0)
                        if tp_val > 0:
                            cli_args.append(f"--target-price={tp_val}")
                    if lots_raw:
                        lots_val = _parse_int(lots_raw, 0, "新手数", min_val=1, max_val=100000)
                        if lots_val > 0:
                            cli_args.append(f"--lots={lots_val}")
                    if reason_raw:
                        cli_args.append(f"--reason={reason_raw}")
                    ok, out = run_cli(cli_args)
                    print(out if ok else f"[失败] {out}")
                else:
                    print("无效操作。")
            except (KeyboardInterrupt, EOFError):
                print("\n已取消。")
        elif choice == "8":
            run_profile_wizard()
        else:
            print("无效选项，请输入 0~8。")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="通用 AI 提示词导出工具 v3.6（支持 Kimi / DeepSeek / 任意 AI）")
    parser.add_argument("--interactive", action="store_true", help="启动交互式中文菜单（首次运行自动引导定制专属策略）")
    parser.add_argument("--no-clipboard", dest="no_clipboard_root", action="store_true", help="仅保存 txt 文件，不写入剪贴板（可放在子命令前或后）")
    sub = parser.add_subparsers(dest="cmd")

    def add_no_clip(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--no-clipboard", dest="no_clipboard_sub", action="store_true", help="仅保存 txt 文件，不写入剪贴板")

    p_market = sub.add_parser("market", help="导出大盘红黄绿灯分析提示词")
    add_no_clip(p_market)

    p_scan = sub.add_parser("scan", help="导出选股扫描分析提示词（默认继承个人策略档案）")
    p_scan.add_argument("--budget", type=float, default=None)
    p_scan.add_argument("--slots", type=int, default=None)
    p_scan.add_argument("--max-price", type=float, default=None)
    p_scan.add_argument("--top-n", type=int, default=350)
    p_scan.add_argument("--style", choices=[s[1] for s in STYLE_MENU], default=None)
    p_scan.add_argument("--max-buys", type=int, default=None)
    p_scan.add_argument("--no-regime", action="store_true", default=False)
    add_no_clip(p_scan)

    p_diag = sub.add_parser("diagnose", help="导出单股诊断排雷提示词")
    p_diag.add_argument("code")
    add_no_clip(p_diag)

    p_rev = sub.add_parser("log-review", help="导出观察账本复盘提示词")
    add_no_clip(p_rev)

    return parser


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args()
    no_clipboard = bool(args.no_clipboard_root or getattr(args, "no_clipboard_sub", False))
    if args.interactive or not args.cmd:
        return run_interactive()
    if args.cmd == "market":
        return do_market(no_clipboard=no_clipboard)
    if args.cmd == "scan":
        return do_scan(
            args.budget,
            args.slots,
            args.max_price,
            args.top_n,
            style=args.style,
            max_buys=args.max_buys,
            no_regime=args.no_regime,
            no_clipboard=no_clipboard,
        )
    if args.cmd == "diagnose":
        return do_diagnose(args.code, no_clipboard=no_clipboard)
    if args.cmd == "log-review":
        return do_log_review(no_clipboard=no_clipboard)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
