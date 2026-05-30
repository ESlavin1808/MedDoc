@echo off
chcp 65001 >nul
title MedDoc — Setup
cd /d "%~dp0"

echo ════════════════════════════════════════════
echo   MedDoc — Установка
echo ════════════════════════════════════════════
echo.
echo Это приложение будет полностью портативным:
echo все зависимости будут установлены в папку проекта.
echo.

:: Проверяем системный Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ОШИБКА] Python не найден! Установите Python 3.10+ с python.org
    pause
    exit /b 1
)

echo [1/4] Создание виртуального окружения...
if exist ".venv" (
    echo   Виртуальное окружение уже существует, пропускаем.
) else (
    python -m venv .venv
    if %errorlevel% neq 0 (
        echo [ОШИБКА] Не удалось создать .venv
        pause
        exit /b 1
    )
    echo   ✓ Виртуальное окружение создано
)

set "PY=%~dp0.venv\Scripts\python.exe"

echo [2/4] Установка зависимостей (может занять 5-15 минут)...
%PY% -m pip install --upgrade pip -q
%PY% -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ОШИБКА] Не удалось установить зависимости
    pause
    exit /b 1
)
echo   ✓ Зависимости установлены

:: Устанавливаем русский язык Tesseract если есть tessdata
echo [3/4] Проверка Tesseract...
if not exist "tessdata\rus.traineddata" (
    echo   Загрузка русского языка Tesseract...
    powershell -Command "Invoke-WebRequest -Uri 'https://github.com/tesseract-ocr/tessdata/raw/main/rus.traineddata' -OutFile '%cd%\tessdata\rus.traineddata'" 2>nul
    if exist "tessdata\rus.traineddata" (
        echo   ✓ Русский язык Tesseract загружен
    ) else (
        echo   ⚠ Не удалось загрузить русский язык Tesseract
        echo     OCR будет работать только на EasyOCR
    )
) else (
    echo   ✓ Русский язык Tesseract уже есть
)

echo [4/4] Инициализация EasyOCR (загрузка модели)...
%PY% -c "import easyocr; easyocr.Reader(['ru'], gpu=False, verbose=False)" 2>nul
echo   ✓ Модель EasyOCR загружена

echo.
echo ════════════════════════════════════════════
echo   Установка завершена!
echo.
echo   Запуск:   run_meddoc.bat
echo   Или:      run_meddoc.vbs  (без консоли)
echo ════════════════════════════════════════════
echo.
pause
