@echo off
rem Diagnostico de PC - lanzador para Windows.
rem Doble clic aqui. Pide permisos de administrador (para leer los discos y los
rem registros del sistema) y abre la interfaz en el navegador.
rem Opcion: INICIAR.bat --sin-admin   (sin permisos de administrador, pruebas limitadas)
setlocal EnableExtensions
title Diagnostico de PC
cd /d "%~dp0"

if /i "%~1"=="--sin-admin" goto buscar_python
if /i "%~1"=="--elevado" goto buscar_python

net session >nul 2>&1
if not errorlevel 1 goto buscar_python

echo Pidiendo permisos de administrador...
set "DIAG_BAT=%~f0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Start-Process -FilePath $env:ComSpec -ArgumentList ('/c \"\"' + $env:DIAG_BAT + '\" --elevado\"') -Verb RunAs; exit 0 } catch { exit 1 }"
if not errorlevel 1 exit /b 0
echo.
echo No se concedieron los permisos de administrador.
echo Se sigue sin ellos: la lectura de discos y algunos registros quedaran sin evaluar.
echo.

:buscar_python
set "PY="
if exist "%~dp0python\python.exe" (
  set PY="%~dp0python\python.exe"
  goto correr
)
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>&1
if not errorlevel 1 (
  set "PY=py -3"
  goto correr
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>&1
if not errorlevel 1 (
  set "PY=python"
  goto correr
)

echo No se encontro Python 3.8 o mas nuevo en este equipo.
echo Se descargara una copia portable (unos 10 MB) en la carpeta "python" de este programa.
echo No se instala nada en Windows.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\descargar_python.ps1"
if exist "%~dp0python\python.exe" (
  set PY="%~dp0python\python.exe"
  goto correr
)
echo.
echo No se pudo conseguir Python. Instalalo desde https://www.python.org/downloads/
echo (marca "Add python.exe to PATH") y vuelve a abrir este archivo.
pause
exit /b 1

:correr
%PY% "%~dp0iniciar.py"
if errorlevel 1 (
  echo.
  echo El programa termino con un error. Revisa los mensajes de arriba.
  pause
)
endlocal
