@echo off
chcp 65001 >nul
title 安装开机自启 · 领卓内容中心

set TASK=领卓内容中心

echo 将创建一个「登录 Windows 后自动启动」的计划任务（只对当前用户，不需要管理员）。
schtasks /query /tn "%TASK%" >nul 2>&1
if not errorlevel 1 (
    echo 已经存在同名任务，先运行 uninstall-autostart.bat 再装。
    pause
    exit /b 1
)

schtasks /create /tn "%TASK%" /sc onlogon /rl limited /f ^
  /tr "wscript.exe \"%~dp0start-hidden.vbs\""

if errorlevel 1 (
    echo 创建失败。可以改用「任务计划程序」手动添加：
    echo   程序：wscript.exe
    echo   参数："%~dp0start-hidden.vbs"
    echo   触发：登录时
    pause
    exit /b 1
)

echo.
echo 已设置：登录后自动在后台启动 http://127.0.0.1:8899/hub
echo 取消：双击 uninstall-autostart.bat
pause