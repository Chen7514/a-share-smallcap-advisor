#!/usr/bin/env python3
"""
Universal Copy-Paste Prompt Exporter for A-Share Assistant v3.4.
Runs local data scripts and packages real-time JSON + analysis rules into a ready-to-paste prompt
for ANY AI (Kimi, DeepSeek, Doubao, Qwen, Yuanbao, ChatGPT, Claude, Gemini, etc.).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CLI_PATH = Path(__file__).resolve().parent / "assistant_cli.py"
EXPORTS_DIR = BASE_DIR / "exports"
PYTHON_EXE = Path(sys.executable)

RULES_SUMMARY = """分析规则（A股小资金稳健风控 v3.4）：
- 沪深300三档红黄绿灯：绿灯(>=MA20)正常最多3仓；黄灯(<MA20但守住MA60且MA20未下行)防守最多1仓；红灯(跌破MA20且跌破MA60或MA20下行)0仓空仓休息。
- 防追高铁律：偏离MA20超过8%或次日高开超3%一律不追；近20日涨幅超40%预警；同行业最多选1只。
- 风险红线：扣非净利为负、归母净利同比暴跌>=30%、未来90天大额解禁>10%、大股东高质押(>=50%)或ST/退市风险一票否决。
- 离场优先级：-7%硬止损 > 移动止盈(最高浮盈>=15%且回撤>=8%) > 策略离场信号；止损后5个交易日冷静期。
- 输出要求：请用通俗中文分4块输出（1.一句话结论含红黄绿灯/建议手数/金额/-7%止损价；2.财报与排雷体检；3.技术面与位置；4.逻辑与催化）。若你支持联网搜索，请顺便补全最新舆情、行业催化和大股东质押情况；无数据如实说明，不要编造。结尾附客观免责声明（仅供学习与模拟观察，不构成投资建议）。"""


def run_cli(cli_args: list[str], timeout: int = 180) -> tuple[bool, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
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
    return False, err or out or f"CLI 退出码 {proc.returncode}"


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

    # macOS
    if sys.platform == "darwin" and shutil.which("pbcopy"):
        try:
            proc = subprocess.run(["pbcopy"], input=content, text=True, encoding="utf-8", timeout=10)
            return proc.returncode == 0
        except Exception:
            return False

    # Linux (Wayland / X11)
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


def build_prompt(task_label: str, json_text: str) -> str:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return (
        f"请你作为我的 A 股小资金稳健分析助手，基于以下本地脚本刚刚抓取的真实数据（{ts}），"
        f"完成【{task_label}】。\n\n"
        f"{RULES_SUMMARY}\n\n"
        f"以下是本地脚本输出的实时 JSON 数据：\n"
        f"```json\n{json_text}\n```\n"
    )


def save_and_notify(task_slug: str, task_label: str, json_text: str, no_clipboard: bool = False) -> Path:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = EXPORTS_DIR / f"{task_slug}_{ts}.txt"
    prompt = build_prompt(task_label, json_text)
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
    save_and_notify("market", "今日大盘红黄绿灯与热门板块分析", data, no_clipboard=no_clipboard)
    return 0


def do_scan(budget: float, slots: int, max_price: float, top_n: int = 350, no_clipboard: bool = False) -> int:
    print(f"正在扫描主板前 {top_n} 只流动性股票（预算 {budget:.0f} 元 / {slots} 仓 / 最高价 {max_price:.0f} 元）...")
    ok, data = run_cli([
        "scan",
        "--top-n", str(top_n),
        "--budget", str(budget),
        "--slots", str(slots),
        "--max-price", str(max_price),
        "--max-ma20-dev", "8",
    ], timeout=240)
    if not ok:
        print(f"[失败] {data}")
        return 1
    save_and_notify("scan", "小资金稳健候选股扫描与分析", data, no_clipboard=no_clipboard)
    return 0


def do_diagnose(code: str, no_clipboard: bool = False) -> int:
    code = code.strip().zfill(6)
    print(f"正在抓取 {code} 的近4期财报、技术指标、解禁与增减持数据...")
    ok, data = run_cli(["diagnose", code])
    if not ok:
        print(f"[失败] {data}")
        return 1
    save_and_notify(f"diagnose_{code}", f"个股 {code} 全面诊断与财报排雷", data, no_clipboard=no_clipboard)
    return 0


def do_log_review(no_clipboard: bool = False) -> int:
    print("正在复盘本地模拟观察账本...")
    ok, data = run_cli(["log-review"])
    if not ok:
        print(f"[失败] {data}")
        return 1
    save_and_notify("log_review", "模拟观察账本复盘与止损/止盈检查", data, no_clipboard=no_clipboard)
    return 0


def _parse_float(raw: str, default: float, label: str, min_val: float = 0.01) -> float:
    cleaned = raw.strip().replace(",", "").rstrip("元万").strip()
    if not cleaned:
        return default
    try:
        val = float(cleaned)
        if val < min_val:
            raise ValueError
        return val
    except ValueError:
        print(f"[提示] {label} 输入无效（{raw}），已使用默认值 {default:g}。")
        return default


def _parse_int(raw: str, default: int, label: str, min_val: int = 1) -> int:
    cleaned = raw.strip().rstrip("手仓只").strip()
    if not cleaned:
        return default
    try:
        val = int(cleaned)
        if val < min_val:
            raise ValueError
        return val
    except ValueError:
        print(f"[提示] {label} 输入无效（{raw}），已使用默认值 {default}。")
        return default


def run_interactive() -> int:
    while True:
        print("\n" + "=" * 56)
        print(" A股小资金分析助手 (v3.4) - 通用 AI 模式")
        print(" 适配：Kimi / DeepSeek / 豆包 / 通义千问 / ChatGPT / Gemini")
        print("=" * 56)
        print(" [1] 查看今日大盘红黄绿灯与热门板块（生成提示词）")
        print(" [2] 扫描今日小资金稳健候选股（生成提示词）")
        print(" [3] 诊断排雷单只股票（输入6位代码，生成提示词）")
        print(" [4] 复盘我的模拟观察账本（生成提示词）")
        print(" [5] 添加股票到模拟观察账本（直接写入本地）")
        print(" [6] 平仓结清模拟观察账本中的股票（直接更新本地）")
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
            try:
                b_str = input("总预算（元，默认 15000，直接回车使用默认）：")
                s_str = input("基础仓位数（默认 3，直接回车使用默认）：")
                p_str = input("单股最高价（元，默认 50，直接回车使用默认）：")
            except (KeyboardInterrupt, EOFError):
                print("\n已取消。")
                continue
            budget = _parse_float(b_str, 15000.0, "总预算")
            slots = _parse_int(s_str, 3, "基础仓位数")
            max_price = _parse_float(p_str, 50.0, "单股最高价")
            do_scan(budget, slots, max_price)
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
                lots_raw = input("手数（默认 1）：")
                reason = input("简短理由（可选）：").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n已取消。")
                continue
            lots = _parse_int(lots_raw, 1, "手数")
            if code and name:
                ok, out = run_cli(["log-add", code, name, "--lots", str(lots), "--reason", reason])
                print(out if ok else f"[失败] {out}")
        elif choice == "6":
            try:
                code = input("请输入要平仓的 6 位股票代码：").strip()
                note = input("离场原因（可选）：").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n已取消。")
                continue
            if code:
                ok, out = run_cli(["log-close", "--code", code, "--note", note])
                print(out if ok else f"[失败] {out}")
        else:
            print("无效选项，请输入 0~6。")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="通用 AI 提示词导出工具（支持 Kimi / DeepSeek / 任意 AI）")
    parser.add_argument("--interactive", action="store_true", help="启动交互式中文菜单")
    parser.add_argument("--no-clipboard", action="store_true", help="仅保存 txt 文件，不写入剪贴板")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("market", help="导出大盘红黄绿灯分析提示词")
    p_scan = sub.add_parser("scan", help="导出选股扫描分析提示词")
    p_scan.add_argument("--budget", type=float, default=15000.0)
    p_scan.add_argument("--slots", type=int, default=3)
    p_scan.add_argument("--max-price", type=float, default=50.0)
    p_scan.add_argument("--top-n", type=int, default=350)

    p_diag = sub.add_parser("diagnose", help="导出单股诊断排雷提示词")
    p_diag.add_argument("code")

    sub.add_parser("log-review", help="导出观察账本复盘提示词")

    args = parser.parse_args()
    if args.interactive or not args.cmd:
        return run_interactive()
    if args.cmd == "market":
        return do_market(no_clipboard=args.no_clipboard)
    if args.cmd == "scan":
        return do_scan(args.budget, args.slots, args.max_price, args.top_n, no_clipboard=args.no_clipboard)
    if args.cmd == "diagnose":
        return do_diagnose(args.code, no_clipboard=args.no_clipboard)
    if args.cmd == "log-review":
        return do_log_review(no_clipboard=args.no_clipboard)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
