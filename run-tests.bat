@echo off
chcp 65001 >nul
title 领卓内容中心 · 冒烟测试
cd /d "%~dp0"

python -m unittest discover -s tests -v
echo.
pause