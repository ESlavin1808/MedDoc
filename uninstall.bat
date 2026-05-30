@echo off
chcp 65001 >nul
title MedDoc — Удаление
cd /d "%~dp0"
echo ═══════════════════════════════════════════
echo   MedDoc — Удаление программы
echo ═══════════════════════════════════════════
echo.
echo ВНИМАНИЕ: Будут удалены ВСЕ медицинские документы,
echo зашифрованные файлы, база данных и исходный код.
echo.
set /p confirm="УДАЛИТЬ ВСЁ? (да/нет): "
if /i not "%confirm%"=="да" (
    echo Отмена.
    pause
    exit /b
)
echo.

echo ▸ Удаляю данные и кэш...
if exist "data" (
    rmdir /s /q "data"
    echo   ✓ data\
)
if exist "__pycache__" (
    rmdir /s /q "__pycache__"
    echo   ✓ __pycache__\
)
echo.
echo ▸ Удаляю файлы...
del /q *.py *.pyc *.log *.txt *.md *.html 2>nul
del /q *.bat *.vbs 2>nul
del /q settings.json 2>nul

echo.
echo ═══════════════════════════════════════════
echo   Удаление завершено.
echo   Остался только uninstall.bat и папки.
echo   Удалите вручную, если пусто.
echo ═══════════════════════════════════════════
pause
