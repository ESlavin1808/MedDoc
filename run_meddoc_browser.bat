@echo off
chcp 65001 >nul
title MedDoc (Browser)
cd /d "%~dp0"

echo ════════════════════════════════════════════
echo   MedDoc — Browser Mode
echo ════════════════════════════════════════════
echo.

:: Используем виртуальное окружение в папке проекта
if exist ".venv\Scripts\python.exe" (
    set "PY=%~dp0.venv\Scripts\python.exe"
) else if exist ".venv\Scripts\python" (
    set "PY=%~dp0.venv\Scripts\python"
) else (
    python --version >nul 2>&1
    if %errorlevel% equ 0 (
        set "PY=python"
    ) else if exist "C:\Program Files\Python311\python.exe" (
        set "PY=C:\Program Files\Python311\python.exe"
    ) else (
        echo [ОШИБКА] Python не найден.
        echo   Запустите setup.bat для установки или установите Python 3.10+.
        pause
        exit /b 1
    )
)

%PY% "%~dp0launcher.py"

if errorlevel 1 (
    echo.
    echo [ОШИБКА] Запуск не удался.
    pause
    exit /b 1
)
