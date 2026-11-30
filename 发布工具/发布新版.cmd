@echo off
setlocal
"%~dp0..\runtime\python\python.exe" -I "%~dp0publish.py" %*
if errorlevel 1 pause
