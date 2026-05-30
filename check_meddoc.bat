@echo off
chcp 65001 >nul
title MedDoc — Диагностика
cd /d "%~dp0"

echo ═══════════════════════════════════════════════
echo   MedDoc — Проверка
echo ═══════════════════════════════════════════════
echo.

:: 1) Проверяем порт
echo [1] Проверка порта 8742...
netstat -ano | findstr :8742 | findstr LISTENING >nul 2>&1
if %errorlevel% equ 0 (
    echo     Порт 8742 занят. Нужно убить процесс.
    echo     Запустите: python _kill_port.py
) else (
    echo     Порт 8742 свободен
)
echo.

:: 2) Проверяем Python
echo [2] Проверка Python...
if exist "venv\Scripts\python.exe" (
    echo     Портативный Python (venv): найден
) else (
    echo     Портативный Python: НЕ найден
    python --version >nul 2>&1
    if %errorlevel% equ 0 (
        for /f "tokens=*" %%i in ('python --version 2^>^&1') do echo     Системный Python: %%i
    ) else (
        echo     Системный Python: НЕ найден
        if exist "C:\Program Files\Python311\python.exe" (
            echo     Python 3.11: найден
        ) else (
            echo     Python: НЕ НАЙДЕН
            echo.
            echo     Решение: запустите setup.bat
        )
    )
)
echo.

:: 3) Пробуем запустить
echo [3] Пробую запустить сервер вручную...
"C:\Program Files\Python311\python.exe" -c "import fastapi, uvicorn, cryptography, pdfplumber, PIL, pytesseract; print('    Все модули: OK')" 2>&1
echo.

echo ═══════════════════════════════════════════════
echo   Если всё OK — запусти run_meddoc.bat
echo   Если порт занят — запусти _kill_port.bat
echo ═══════════════════════════════════════════════
pause
