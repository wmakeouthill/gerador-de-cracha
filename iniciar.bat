@echo off
setlocal
cd /d "%~dp0"

if exist "GeradorDeCrachas.exe" (
    start "" "%~dp0GeradorDeCrachas.exe"
    exit /b 0
)

where python >nul 2>nul
if %errorlevel%==0 (
    echo Iniciando Gerador de Crachas - Rio Sul Supermercados...
    python gerar_crachas.py
    pause
    exit /b %errorlevel%
)

echo GeradorDeCrachas.exe nao encontrado nesta pasta.
echo Para rodar sem Python, gere o executavel uma vez com criar_exe.bat.
pause
exit /b 1
