# A-Share Assistant Universal Workspace (v3.6)

This workspace provides an AI-agnostic, personalized A-share stock analysis & risk-audit toolkit (v3.6).

- Primary workflow instructions: see `SKILL.md` (run the onboarding interview if `config/user_profile.json` is not yet configured, and always surface `data_quality.warnings` when non-empty).
- Unified CLI entry point: `scripts/assistant_cli.py` (with `profile-show`, `profile-set`, `market`, `scan`, `diagnose`, `log-add`, `log-review`, `log-close`, `log-update`, `log-delete`).
- Standard local MCP stdio server (zero extra dependencies, 10 tools): `scripts/mcp_server.py`.
- Copy-paste prompt exporter & interactive onboarding wizard: `scripts/prompt_exporter.py`.
- User strategy profile (git-ignored): `config/user_profile.json` (template: `config/user_profile.example.json`).
- Local paper-trading observation journal (git-ignored): `journal/observation_log.json`.

Never fabricate stock prices or financial metrics, never assume a fixed budget or strategy before checking the user's profile, and always surface `data_quality.warnings` to the user.
