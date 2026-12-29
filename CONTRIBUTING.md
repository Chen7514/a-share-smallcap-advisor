# Contributing

Thanks for your interest in contributing to **a-share-smallcap-advisor**!

## Development Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Running Tests

The unit test suite runs completely offline:

```bash
python -m unittest discover -s tests -v
```

Syntax and script checks:

```bash
python -m py_compile scripts/assistant_cli.py scripts/mcp_server.py scripts/prompt_exporter.py
bash -n setup.sh
```

## Guidelines

1. Keep `scripts/mcp_server.py` **zero extra dependencies** (Python stdlib only).
2. Never commit personal files (`config/user_profile.json`, `journal/observation_log.json`, `cache/`, `exports/`).
3. Keep line endings consistent with `.gitattributes` (LF for `.py`/`.md`/`.sh`/`.yml`, CRLF for `.bat`/`.ps1`).
4. Add or update unit tests in `tests/` when changing CLI, MCP, or exporter behavior.
5. Submit focused Pull Requests with a clear summary of what changed and how it was tested.
