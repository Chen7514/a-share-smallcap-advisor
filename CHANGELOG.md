# Changelog

All notable changes to this project are documented in this file.

## [3.6.0] - 2026-12-29

### Added
- Full paper-trading journal CRUD: `log-update` / `log-delete` CLI commands and `ashare_log_update` / `ashare_log_delete` MCP tools (now **10 MCP tools** total).
- Offline unit test suite under `tests/` covering `assistant_cli.py`, `mcp_server.py`, and `prompt_exporter.py`.
- Cross-platform CI matrix (`ubuntu-latest` Python 3.10/3.11/3.12 + `windows-latest` Python 3.12) using Node 24 actions (`actions/checkout@v7`, `actions/setup-python@v7`).
- GitHub community health files (`CHANGELOG.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, issue & PR templates).

### Changed
- Parallelized network I/O across `market`, `diagnose`, `log-review`, and CNINFO industry fallback with a thread-safe `MarketDataProvider`.
- Atomic JSON writes (`temp + os.replace`) and strict zero-NaN JSON serialization across CLI output.
- Non-root Docker image (`appuser` uid 10001) with OCI labels and stricter `.dockerignore`.
- Normalized line endings via `.gitattributes` (LF for code/docs/CI/shell, CRLF for `.bat`/`.ps1`).
- Updated `SKILL.md`, `AGENTS.md`, `README.md`, `README_EN.md`, and SVG previews to `v3.6` and 10 MCP tools.

### Fixed
- Eastmoney flat single-stock response parsing and partial-batch sector drop on non-zero exit.
- Bare `int()`/`float()` crashes and malformed arg handling in `mcp_server.py` (now rejects booleans and returns structured errors).
- Dash-prefixed notes (`--note=-7%止损`) in CLI, MCP, and prompt exporter using `--flag=value` and `--`.
- `log-close` overwriting already-closed entries, `--id` priority, and `log-review` misclassifying missing-`exit_price` closed entries.
- `profile-set` preserving `respect_regime`; `scan` `--style` preset inheritance, `exit_today` guard, and pre-industry pool truncation.
- `blind_backtest_1m.py` & `walkforward_1y.py` suspension handling, T+1 exit semantics, and dynamic `hist_count`.
- `setup.ps1` `2>$null` terminating error under `ErrorActionPreference = "Stop"` and missing `call npx` in the optional Hub `.bat` launcher.

## [3.5.3] - 2026-12-29
- Improved MCP tool schemas, descriptions, and annotations for Glama TDQS (`3.7 -> 4.4 / 5.0`).

## [3.5.2] - 2026-12-29
- Added 4-layer industry fallback (cache -> Eastmoney -> Sina -> CNINFO -> A-code name cache) and 30-day cache.
- Added README hero comparison table and Glama badges.

## [3.5.1] - 2026-12-28
- Fixed 10 issues from Codex user-perspective testing, added `MyTT` to `requirements.txt`, and fixed `setup.ps1` MCP check.

## [3.5.0] - 2026-12-28
- Introduced personalized user strategy profiles (`config/user_profile.json`) with 6 built-in strategy styles and onboarding interview.
