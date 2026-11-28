@echo off
chcp 65001 >nul
title 领卓内容中心 · 公网访问
cd /d "%~dp0"
set PORT=8899

echo ============================================
echo   领卓内容中心 · 公网访问
echo ============================================
echo.

if not exist tools\cloudflared.exe (
    echo [缺少 cloudflared.exe]
    echo 请下载官方文件放到 tools\cloudflared.exe：
    echo https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
    echo.
    pause
    exit /b 1
)

rem 已有服务在跑时，无法保证它带着访问码，直接退出更安全
netstat -ano | findstr ":%PORT%" | findstr "LISTENING" >nul
if not errorlevel 1 (
    echo [停止] 端口 %PORT% 上已有服务在运行。
    echo        公网模式必须由本脚本带着访问码启动，请先关掉旧的「领卓内容中心」窗口再运行本脚本。
    pause
    exit /b 1
)

if "%LZ_HUB_KEY%"=="" set /p LZ_HUB_KEY=设置访问码（只给同事，别外传）:
if "%LZ_HUB_KEY%"=="" (
    echo 访问码不能为空
    pause
    exit /b 1
)

echo.
echo   启动服务（%PORT%），访问码已生效…
start "领卓内容中心" cmd /k python studio\app.py --port %PORT%
timeout /t 3 >nul

echo.
echo   访问方式：打开下面的公网地址，在登录页输入访问码。
echo   访问码不会再出现在 URL 里，登录一次这台设备 7 天免输。
echo.

if not "%LZ_TUNNEL_TOKEN%"=="" (
    echo   使用固定隧道（Zero Trust Token），地址不会变。
    tools\cloudflared.exe tunnel run --token %LZ_TUNNEL_TOKEN%
) else (
    echo   临时隧道：地址每次重启都会变（https://xxxx.trycloudflare.com）。
    echo   想固定地址：在 Cloudflare 建命名隧道，把 Token 设到环境变量 LZ_TUNNEL_TOKEN 再运行本脚本。
    echo.
    tools\cloudflared.exe tunnel --url http://127.0.0.1:%PORT%
)
pause