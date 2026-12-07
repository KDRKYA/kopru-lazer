@echo off
chcp 65001 >nul
title Kopru Lazer Yazi - sunucu (bu pencereyi kapatma)
cd /d "%~dp0"
echo Kopru Lazer Yazi baslatiliyor...
echo Bu pencere acik kaldigi surece oyun ve panel calisir. Kapatinca durur.
start "" /b powershell -NoProfile -Command "Start-Sleep 2; Start-Process http://localhost:8765/panel.html"
py server.py
pause
