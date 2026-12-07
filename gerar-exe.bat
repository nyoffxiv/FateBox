@echo off
setlocal
cd /d "%~dp0"
echo ============================================
echo  Gerando o FGA Multibox.exe
echo  (precisa de Python 3.10+ e internet)
echo ============================================
where py >nul 2>nul
if errorlevel 1 (
  echo Python nao encontrado. Instale em python.org e marque "Add to PATH".
  pause & exit /b 1
)
py -3 -m pip install --upgrade pip pyinstaller || (pause & exit /b 1)
py -3 -m PyInstaller --noconfirm --clean --onefile --noconsole --uac-admin ^
  --name "FGA Multibox" ^
  --icon "assets\icon.ico" ^
  --add-data "fga_multibox\web;fga_multibox\web" ^
  run.py || (echo Falhou. & pause & exit /b 1)
echo.
echo Pronto! O programa esta em: dist\FGA Multibox.exe
echo Copie so esse arquivo para onde quiser (ex.: Area de Trabalho).
pause
