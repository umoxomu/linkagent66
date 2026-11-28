@echo off
chcp 65001 >nul
title 停止领卓内容中心
set PORT=8899
set FOUND=0

echo 正在检查 %PORT% 端口…
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%PORT%" ^| findstr "LISTENING"') do (
    echo   停止进程 %%a
    taskkill /PID %%a /F >nul 2>&1
    set FOUND=1
)

if "%FOUND%"=="0" (
    echo   端口 %PORT% 上没有在跑的服务。
) else (
    echo   已停止。要重新启动请双击 start-studio.bat。
)
pause