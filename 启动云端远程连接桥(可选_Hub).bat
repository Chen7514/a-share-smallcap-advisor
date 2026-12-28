@echo off
chcp 65001 >nul
title 云端 AI 远程连接桥 (可选 - MCP Hub)
echo 说明：本启动器仅用于需要「公网远程 MCP/OpenAPI 地址」的云端网页 AI
echo （如 Gemini 网页版、Claude.ai、ChatGPT 开发者模式、Meta Muse、Open WebUI 等）。
echo 如果你用的是 Kimi/DeepSeek 网页版，请直接双击「启动股票分析助手(通用模式).bat」。
echo 如果你用的是 Cherry Studio/Cursor/Trae/Claude Desktop/Kimi Code，请直接导入
echo 自动生成的 mcp_config_本地MCP配置.json，无需本工具。
echo.
where node >nul 2>nul
if %errorlevel% neq 0 (
    echo [错误] 未检测到 Node.js。请先安装 Node.js 18+ LTS：https://nodejs.org/
    echo.
    pause
    exit /b 1
)
where npx >nul 2>nul
if %errorlevel% neq 0 (
    echo [错误] 未检测到 npx，请重新安装 Node.js 18+ LTS：https://nodejs.org/
    echo.
    pause
    exit /b 1
)
npx -y gemini-local-master-hub
echo.
pause
