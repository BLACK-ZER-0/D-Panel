@echo off
setlocal
cd /d "%~dp0\.."
python cli\ddos_cli.py %*
