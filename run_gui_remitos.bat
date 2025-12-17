@echo off
REM Lanzar GUI para renombrar remitos
SETLOCAL
REM Si Tesseract no está en PATH, puedes establecer la ruta aquí:
REM set TESSERACT_PATH=C:\Program Files\Tesseract-OCR\tesseract.exe
REM set PYTHONPATH=%CD%

where python >nul 2>&1
if errorlevel 1 (
  echo Python no encontrado en PATH.
  pause
  exit /b 1
)

REM Ejecutar GUI
python gui_remitos.py

ENDLOCAL
