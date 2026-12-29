#!/usr/bin/env bash
set -euo pipefail

INSTALL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONUTF8=1

echo "=================================================="
echo " A-Share Smallcap Advisor (v3.6) Setup"
echo " Install Dir: $INSTALL_DIR"
echo "=================================================="

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 not found. Please install Python 3.10+."
  exit 1
fi

python3 - <<'PY'
import sys
if sys.version_info < (3, 10):
    raise SystemExit(f"[ERROR] Python 3.10+ required, got {sys.version.split()[0]}")
print(f"[OK] Detected Python {sys.version.split()[0]}")
PY

mkdir -p "$INSTALL_DIR/config" "$INSTALL_DIR/journal" "$INSTALL_DIR/cache" "$INSTALL_DIR/data" "$INSTALL_DIR/exports"
if [ ! -f "$INSTALL_DIR/journal/observation_log.json" ]; then
  printf '[]\n' > "$INSTALL_DIR/journal/observation_log.json"
fi

VENV_DIR="$INSTALL_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"
if [ ! -x "$VENV_PY" ]; then
  echo "[1/4] Creating virtual environment .venv ..."
  python3 -m venv "$VENV_DIR"
else
  echo "[1/4] .venv already exists, skipping."
fi

echo "[2/4] Installing dependencies (Tsinghua mirror -> PyPI fallback) ..."
"$VENV_PY" -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple --timeout 15 --retries 2 --quiet || true
if ! "$VENV_PY" -m pip install -r "$INSTALL_DIR/requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple --timeout 15 --retries 2; then
  echo "[INFO] Mirror failed, falling back to official PyPI ..."
  "$VENV_PY" -m pip install -r "$INSTALL_DIR/requirements.txt"
fi

echo "[3/4] Generating personalized SKILL, skill zip, and MCP config ..."
"$VENV_PY" - "$INSTALL_DIR" "$VENV_PY" <<'PY'
import json, sys, zipfile
from pathlib import Path

install_dir = Path(sys.argv[1])
venv_py = sys.argv[2]

skill_src = install_dir / "SKILL.md"
skill_out = install_dir / "SKILL_通用AI指令.md"
skill_text = skill_src.read_text(encoding="utf-8").replace("__INSTALL_DIR__", str(install_dir)).replace("\\", "/")
skill_out.write_text(skill_text, encoding="utf-8")

skill_zip = install_dir / "a-share-smallcap-advisor-skill.zip"
with zipfile.ZipFile(skill_zip, "w", zipfile.ZIP_DEFLATED) as zf:
    zf.write(skill_out, "SKILL.md")

mcp_cfg = {
    "mcpServers": {
        "a-share-assistant": {
            "command": venv_py,
            "args": [str(install_dir / "scripts" / "mcp_server.py")],
            "env": {"PYTHONUTF8": "1"},
        }
    }
}
(install_dir / "mcp_config.local.json").write_text(
    json.dumps(mcp_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
PY

echo "[4/4] Running dependency, CLI & MCP smoke checks ..."
"$VENV_PY" -c "import MyTT, akshare, pandas, numpy, requests, bs4, lxml"
"$VENV_PY" "$INSTALL_DIR/scripts/assistant_cli.py" --help >/dev/null
"$VENV_PY" "$INSTALL_DIR/scripts/assistant_cli.py" log-review >/dev/null
"$VENV_PY" - "$INSTALL_DIR/scripts/mcp_server.py" <<'PY'
import json, subprocess, sys
reqs = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
]
p = subprocess.run([sys.executable, sys.argv[1]], input="\n".join(json.dumps(r) for r in reqs) + "\n", text=True, capture_output=True, check=True)
lines = [json.loads(ln) for ln in p.stdout.splitlines() if ln.strip()]
tools = [t["name"] for t in lines[1]["result"]["tools"]]
assert len(tools) == 10, f"Expected 10 MCP tools, got {len(tools)}"
for req in ("ashare_profile_get", "ashare_log_update", "ashare_log_delete"):
    assert req in tools, f"Missing tool: {req}"
PY

echo ""
echo "[DONE] Setup and smoke checks passed!"
echo "  - Interactive mode: $VENV_PY scripts/prompt_exporter.py --interactive"
echo "  - Local MCP config: $INSTALL_DIR/mcp_config.local.json"
echo "  - Skill prompt:     $INSTALL_DIR/SKILL_通用AI指令.md"
