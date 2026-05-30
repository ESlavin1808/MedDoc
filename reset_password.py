#!/usr/bin/env python3
"""MedDoc — сброс пароля.
Запустите для удаления существующего пароля и создания нового.
ВНИМАНИЕ: Все загруженные документы останутся, но ключ шифрования изменится,
и старые файлы станут недоступны.
"""
import os, sys, shutil

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(PROJECT_DIR, "data")

if not os.path.exists(DATA_DIR):
    print("Нет данных для сброса.")
    sys.exit(0)

print("=" * 50)
print("  MedDoc — Сброс пароля")
print("=" * 50)
print()
print("Это удалит существующий пароль и ключ шифрования.")
print("Все загруженные документы станут НЕДОСТУПНЫ.")
print()
ans = input("Продолжить? (да/нет): ")
if ans.lower() != "да":
    print("Отмена.")
    sys.exit(0)

# Удаляем файлы аутентификации
for f in [".password.hash", ".key.salt", ".recovery.txt"]:
    path = os.path.join(DATA_DIR, f)
    if os.path.exists(path):
        os.unlink(path)
        print(f"  Удалён: {f}")

print()
print("Пароль сброшен. Запустите run_meddoc.bat и создайте новый пароль.")
print("Старые документы в БД останутся, но их файлы не расшифровать.")
input("Нажмите Enter для выхода...")
