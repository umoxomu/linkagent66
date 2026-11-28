@echo off
chcp 65001 >nul
title 取消开机自启 · 领卓内容中心

set TASK=领卓内容中心
schtasks /delete /tn "%TASK%" /f >nul 2>&1
if errorlevel 1 (
    echo 没有找到「%TASK%」任务，可能本来就没装。
) else (
    echo 已取消开机自启。
)
pause