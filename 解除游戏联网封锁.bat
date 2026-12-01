@echo off
chcp 65001 >nul
title 解除 Meme Mayhem 联网封锁

net session >nul 2>&1
if not "%errorLevel%"=="0" (
    echo 需要管理员权限，正在请求提升……
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

netsh advfirewall firewall delete rule name="AIUM-Block-MemeMayhem-Out"
netsh advfirewall firewall delete rule name="AIUM-Block-MemeMayhem-In"

echo.
echo 已解除封锁，游戏网络恢复正常。
pause
