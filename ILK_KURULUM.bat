@echo off
chcp 65001 >nul
title Kopru Lazer - ilk kurulum (yeni bilgisayar)
cd /d "%~dp0"
echo ============================================================
echo  Kopru Lazer - yeni bilgisayara ilk kurulum
echo  Gerekenler: Python, .NET 9 masaustu calisma zamani, WebView2
echo  ve TikTok baglanti kutuphanesi. Hepsi Microsoft'un winget'i ile kurulur.
echo ============================================================
echo.
where winget >nul 2>nul || (echo winget bulunamadi. Microsoft Store'dan "Uygulama Yukleyici" (App Installer) kur, sonra tekrar calistir. & pause & exit /b 1)

echo [1/4] Python...
where py >nul 2>nul && (echo   Python zaten kurulu.) || winget install -e --id Python.Python.3.13 --accept-package-agreements --accept-source-agreements

echo [2/4] .NET 9 masaustu calisma zamani...
winget install -e --id Microsoft.DotNet.DesktopRuntime.9 --accept-package-agreements --accept-source-agreements

echo [3/4] WebView2...
winget install -e --id Microsoft.EdgeWebView2Runtime --accept-package-agreements --accept-source-agreements

echo [4/4] TikTok baglanti kutuphanesi...
py -m pip install --upgrade TikTokLive || "%LocalAppData%\Programs\Python\Python313\python.exe" -m pip install --upgrade TikTokLive

echo.
echo Bitti. Simdi KopruLazer.exe'yi ac.
echo (Python yeni kurulduysa once bu pencereyi kapat, bilgisayari bir kez yeniden baslat.)
pause
