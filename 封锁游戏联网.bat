@echo off
chcp 65001 >nul
title 封锁 Meme Mayhem 联网（测试用）

net session >nul 2>&1
if not "%errorLevel%"=="0" (
    echo 需要管理员权限，正在请求提升……
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

set "GAME=E:\steam\steamapps\common\Meme Mayhem\Meme Mayhem.exe"

if not exist "%GAME%" (
    echo 找不到游戏主程序：%GAME%
    pause
    exit /b 1
)

netsh advfirewall firewall delete rule name="AIUM-Block-MemeMayhem-Out" >nul 2>&1
netsh advfirewall firewall delete rule name="AIUM-Block-MemeMayhem-In" >nul 2>&1

netsh advfirewall firewall add rule name="AIUM-Block-MemeMayhem-Out" dir=out action=block program="%GAME%" enable=yes profile=any
netsh advfirewall firewall add rule name="AIUM-Block-MemeMayhem-In" dir=in action=block program="%GAME%" enable=yes profile=any

echo.
echo 已封锁这款游戏的网络出入。请回到游戏测试。
echo 测完记得双击「解除游戏联网封锁.bat」恢复。
pause
