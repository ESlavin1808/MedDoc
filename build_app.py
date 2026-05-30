#!/usr/bin/env python3
"""
MedDoc — Сборка standalone .exe через PyInstaller.

Требования:
  - Python 3.11+
  - pip install PyInstaller

Сборка:
  python build_app.py            # многопапочная сборка (быстрее)
  python build_app.py --onefile  # один .exe (дольше, но компактнее)
  python build_app.py --clean    # пересобрать с нуля
  python build_app.py --console  # с консолью (для отладки)

После сборки:
  - Inno Setup: скомпилировать MedDoc.iss → MedDoc_Setup.exe
  - Либо просто скопировать папку dist/MedDoc куда угодно
"""
import sys, os, shutil, subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)

# ─── Параметры ──────────────────────────────────────
NAME = 'MedDoc'
ONEFILE = '--onefile' in sys.argv
CONSOLE = '--console' in sys.argv
CLEAN   = '--clean' in sys.argv

# Сначала пробуем build_venv (чистое окружение → меньше размер)
VENV_PY = os.path.join(ROOT, 'build_venv', 'Scripts', 'python.exe')
if os.path.isfile(VENV_PY):
    PYTHON = VENV_PY
    print(f'Using build_venv: {VENV_PY}')
else:
    PYTHON = sys.executable
    print(f'Using system Python: {PYTHON}')

# ─── Очистка ────────────────────────────────────────
if CLEAN:
    for d in ['build', 'dist']:
        path = os.path.join(ROOT, d)
        if os.path.isdir(path):
            shutil.rmtree(path)
            print(f'  clean: {d}')

# ─── Сборка PyInstaller ──────────────────────────────
print(f'\nBuilding {NAME}.exe...')
print(f'  Mode: {"onefile" if ONEFILE else "folder"}')
print(f'  Console: {"yes" if CONSOLE else "no"}')
print()

cmd = [
    PYTHON, '-m', 'PyInstaller',
    '--name', NAME,
    '--noconfirm',
    '--add-data', f'templates{os.pathsep}templates',
    '--hidden-import', 'uvicorn',
    '--hidden-import', 'uvicorn.logging',
    '--hidden-import', 'uvicorn.loops.auto',
    '--hidden-import', 'uvicorn.protocols.http.auto',
    '--hidden-import', 'uvicorn.protocols.websockets.auto',
    '--hidden-import', 'websockets',
    '--hidden-import', 'cryptography',
    '--hidden-import', 'pdfplumber',
    '--hidden-import', 'httpx',
    '--hidden-import', 'PIL',
    '--hidden-import', 'PIL._imaging',
    '--hidden-import', 'PIL.Image',
    '--hidden-import', 'PIL.ImageFilter',
    '--hidden-import', 'PIL.ImageEnhance',
    '--hidden-import', 'PIL.ImageOps',
    '--exclude-module', 'tkinter',
    '--exclude-module', 'test',
    '--exclude-module', 'unittest',
]

if not CONSOLE:
    cmd.append('--noconsole')
if ONEFILE:
    cmd.append('--onefile')
else:
    cmd.append('--onedir')

cmd.append('main.py')

rc = subprocess.run(cmd).returncode
if rc != 0:
    print('\n[FAIL] Build error!')
    sys.exit(1)

# ─── Копируем документацию ──────────────────────────
dist_dir = os.path.join(ROOT, 'dist', NAME)
for f in ['README.md', 'LICENSE', 'requirements.txt']:
    src = os.path.join(ROOT, f)
    if os.path.isfile(src):
        shutil.copy2(src, dist_dir)
        print(f'  copied: {f}')

# ─── Размер ──────────────────────────────────────────
for dp, _, fn in os.walk(dist_dir):
    for f in fn:
        pass
total = sum(os.path.getsize(os.path.join(dp, f))
            for dp, _, fn in os.walk(dist_dir) for f in fn)
exe = os.path.join(dist_dir, NAME + '.exe')
print(f'\n[DONE] {exe}')
print(f'  Size: {total / 1024 / 1024:.0f} MB')
