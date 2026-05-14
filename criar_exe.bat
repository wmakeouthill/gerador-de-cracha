@echo off
setlocal
cd /d "%~dp0"

echo Criando executavel do Gerador de Crachas...

where python >nul 2>nul
if not %errorlevel%==0 (
    echo Python nao encontrado neste computador.
    echo Instale Python apenas nesta maquina de build e rode este arquivo novamente.
    pause
    exit /b 1
)

python -m pip install -r requirements-build.txt
if not %errorlevel%==0 (
    echo Falha ao instalar dependencias de build.
    pause
    exit /b 1
)

python -m PyInstaller --noconfirm --clean --onefile --windowed --name GeradorDeCrachas --hidden-import preview_server --add-data "preview.html;." --add-data "assets;assets" gerar_crachas.py
if not %errorlevel%==0 (
    echo Falha ao criar o executavel.
    pause
    exit /b 1
)

copy /Y "dist\GeradorDeCrachas.exe" "GeradorDeCrachas.exe" >nul
if not %errorlevel%==0 (
    echo O executavel foi gerado, mas nao foi possivel copiar para a raiz da pasta.
    echo Veja em dist\GeradorDeCrachas.exe.
    pause
    exit /b 1
)

echo.
echo Pronto: GeradorDeCrachas.exe foi criado nesta pasta.
echo Agora qualquer computador Windows pode abrir iniciar.bat sem ter Python instalado.
pause
