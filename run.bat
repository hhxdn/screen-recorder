@echo off
rem Windows 启动脚本：双击运行
cd /d "%~dp0"
set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" (
  where python >nul 2>nul && set PY=python
)
if "%PY%"=="" (
  echo 没有找到 Python，请先安装 Python 3.9+ 并勾选 Add to PATH
  pause
  exit /b 1
)
%PY% main.py
if errorlevel 1 pause
