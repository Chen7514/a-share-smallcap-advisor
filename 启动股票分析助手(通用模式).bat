@echo off
chcp 65001 >nul
title A股小资金分析助手 - 通用 AI 模式 (Kimi / DeepSeek / 任意 AI)
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [提示] 尚未检测到虚拟环境 .venv，请先双击运行「一键安装环境.bat」。
    echo.
    pause
    exit /b 1
)
set PYTHONUTF8=1
"%~dp0.venv\Scripts\python.exe" "%~dp0scripts\prompt_exporter.py" --interactive
echo.
pause
