@echo off
rem Levanta el manager (Docker) y los agentes de este equipo; ver start_manager.ps1.
powershell -NoProfile -File "%~dp0start_manager.ps1" %*
if errorlevel 1 (
  echo.
  echo Algo no arranco: el detalle esta en runtime\start_manager.log
  pause
)
