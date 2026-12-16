@echo off
REM ==========================================================================
REM  Build do executavel unico (.exe) - Robo Transparencia CREA-MS
REM  Requisitos: Python 3.10+ (64 bits) para Windows, com "tcl/tk" (padrao).
REM ==========================================================================
setlocal
cd /d "%~dp0"

if not exist .venv (
    echo [1/4] Criando ambiente virtual...
    py -3 -m venv .venv || python -m venv .venv || goto :erro
)
call .venv\Scripts\activate.bat || goto :erro

echo [2/4] Instalando dependencias...
python -m pip install --upgrade pip >nul
pip install -r requirements-desktop.txt || goto :erro

echo [3/4] Executando testes offline...
python -m unittest discover -s tests || goto :erro

echo [4/4] Gerando executavel...
REM Equivalente em linha de comando (o .spec ja contem tudo isto):
REM pyinstaller --onefile --windowed --name RoboTransparencia_CREA-MS --icon assets\crea_ms.ico ^
REM   --add-data "assets\crea_ms_logo.png;assets" --add-data "assets\crea_ms.ico;assets" ^
REM   --add-data "config_portais.json;." --hidden-import PIL._tkinter_finder app.py
pyinstaller --noconfirm --clean crea_ms_transparencia.spec || goto :erro

copy /Y config_portais.json dist\config_portais.json >nul
echo.
echo ==========================================================
echo  Pronto: dist\RoboTransparencia_CREA-MS.exe
echo  (config_portais.json ao lado do .exe pode ser editado)
echo ==========================================================
pause
exit /b 0

:erro
echo.
echo *** Falha no build. Veja as mensagens acima. ***
pause
exit /b 1
