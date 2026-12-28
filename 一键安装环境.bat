@echo off
chcp 65001 >nul
title A股小资金分析助手 - 一键安装环境
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
echo.
pause
