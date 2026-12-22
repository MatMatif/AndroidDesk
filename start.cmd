@echo off
rem Lance le programme PC AndroidDesk sans fenetre (journal : server\androiddesk.log).
start "" "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" "%~dp0server\androiddesk.py"
