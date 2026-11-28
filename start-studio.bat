@echo off
chcp 65001 >nul
title 领卓内容中心
cd /d "%~dp0"
set PORT=8899

echo ============================================
echo   领卓内容中心
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 没找到 python，请先安装 Python 3
    pause
    exit /b 1
)

netstat -ano | findstr ":%PORT%" | findstr "LISTENING" >nul
if not errorlevel 1 (
    echo [提示] 端口 %PORT% 已经有服务在跑，直接打开页面即可。
    echo        要重启请先关掉旧的服务窗口。
    start "" "http://127.0.0.1:%PORT%/hub"
    pause
    exit /b 0
)

echo   启动服务中…（这个窗口关掉，服务就停）
start "领卓内容中心" cmd /k python studio\app.py --port %PORT%

echo   等待服务就绪…
powershell -NoProfile -Command "for($i=0;$i -lt 40;$i++){try{$r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 http://127.0.0.1:%PORT%/healthz; if($r.StatusCode -eq 200){Start-Process 'http://127.0.0.1:%PORT%/hub'; exit 0}}catch{}; Start-Sleep -Milliseconds 250}; exit 1"
if errorlevel 1 (
    echo [提示] 10 秒内没起来，看一下新开的服务窗口里的报错。
)

echo.
echo   关闭新开的「领卓内容中心」窗口即停止服务。
echo   首次运行如果弹出防火墙提示，请选择"允许访问"。
echo ============================================
pause