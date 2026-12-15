@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Создаю виртуальное окружение...
    python -m venv .venv || goto :error
    ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
    ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || goto :error
)

".venv\Scripts\python.exe" run.py %*
goto :eof

:error
echo.
echo Не удалось подготовить окружение. Проверьте, что установлен Python 3.11+.
pause
