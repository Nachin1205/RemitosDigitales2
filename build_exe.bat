@echo off
REM Build one-folder app with bundled Tesseract and tessdata (spa+eng)
SETLOCAL ENABLEDELAYEDEXPANSION
title Build Renombrar Remitos

REM === Resolver comando de Python (python o python3) ===
set "PY=python"
where %PY% >nul 2>&1
if errorlevel 1 (
  set "PY=python3"
  where %PY% >nul 2>&1 || (
    echo [ERROR] No se encontro Python en PATH. Instala Python 3.x e intenta de nuevo.
    exit /b 1
  )
)

echo === Verificando dependencias ===
%PY% -m pip --version >nul 2>&1 || (
  echo [ERROR] pip no disponible. Reinstala Python con pip habilitado.
  exit /b 1
)

%PY% -m pip show pyinstaller >nul 2>&1 || (
  echo [INFO] Instalando PyInstaller...
  %PY% -m pip install --upgrade pyinstaller || exit /b 1
)

%PY% -m pip show tkinterdnd2 >nul 2>&1 || (
  echo [INFO] Instalando tkinterdnd2...
  %PY% -m pip install tkinterdnd2 || echo [ADVERTENCIA] No se pudo instalar tkinterdnd2; se intentara continuar.
)

if not exist tesseract\tesseract.exe (
  echo [ERROR] Falta tesseract\tesseract.exe. Copia Tesseract y tessdata aqui.
  echo   Estructura esperada:
  echo     tesseract\tesseract.exe
  echo     tesseract\tessdata\spa.traineddata (y eng.traineddata si usas eng+spa)
  exit /b 1
)

set OUTDIR=dist\RenombrarRemitos
if exist build rmdir /s /q build >nul 2>&1
if exist "%OUTDIR%" rmdir /s /q "%OUTDIR%" >nul 2>&1

echo === Construyendo ejecutable ===
%PY% -m PyInstaller --noconsole --name "RenombrarRemitos" ^
  --collect-all tkinterdnd2 ^
  --add-binary "tesseract/tesseract.exe;tesseract" ^
  --add-data "tesseract/tessdata;tesseract/tessdata" ^
  --add-data "Logo Tucumind.webp;." ^
  gui_remitos.py
if errorlevel 1 (
  echo [ERROR] PyInstaller fallo. Revisa los mensajes anteriores.
  exit /b 1
)

if exist "%OUTDIR%\RenombrarRemitos.exe" (
  echo [OK] Hecho. Carpeta: %OUTDIR%
) else (
  echo [ERROR] No se encontro %OUTDIR%\RenombrarRemitos.exe
  echo Revisa que no haya errores arriba y que tengas permisos de escritura.
  exit /b 1
)

ENDLOCAL
