@echo off
rem Diagnostico de PC - deja el programa listo para usarse sin internet en otros Windows.
rem Descarga una copia portable de Python dentro de la carpeta "python".
rem Ejecutalo una vez (con internet) en la copia que vas a llevar en el pendrive.
setlocal EnableExtensions
title Diagnostico de PC - preparar pendrive
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\descargar_python.ps1"
echo.
if exist "%~dp0python\python.exe" (
  echo Listo. Copia esta carpeta completa al pendrive y en cada PC abre INICIAR.bat.
  echo Opcional: copia smartctl.exe en la carpeta "herramientas" para el SMART completo.
) else (
  echo No se pudo descargar Python. Revisa la conexion a internet y vuelve a intentarlo.
)
echo.
pause
endlocal
