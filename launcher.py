#!/usr/bin/env python3
"""
MedDoc — Launcher
Запускает сервер в фоновом процессе (без окна консоли).
Используется run_meddoc.bat и run_meddoc.vbs
"""
import subprocess
import time
import sys
import os
import urllib.request
import json

PORT = 8742
HOST = "127.0.0.1"
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

# Определяем Python: предпочитаем портативный venv
VENV_PYTHON = os.path.join(PROJECT_ROOT, "venv", "Scripts", "python.exe")
if os.path.isfile(VENV_PYTHON):
    PYTHON = VENV_PYTHON
    log("Using venv Python")
else:
    # Use the same Python that runs this script
    PYTHON = sys.executable

def log(msg):
    """Печать в консоль (без эмодзи для совместимости с cp1251)."""
    print(f"[MedDoc] {msg}")

# ─── 1. Проверим что python существует ──────────────
if not os.path.isfile(PYTHON):
    log(f"[FAIL] Python not found: {PYTHON}")
    sys.exit(1)

# ─── 2. Убить старый процесс на порту ───────────────
log("Stopping old server on port %d..." % PORT)
try:
    r = subprocess.run(
        'netstat -ano | findstr :%d | findstr LISTENING' % PORT,
        shell=True, capture_output=True, text=True, timeout=5
    )
    for line in r.stdout.split('\n'):
        line = line.strip()
        if not line or 'LISTENING' not in line:
            continue
        # Разные локали netstat выводят в разном формате.
        # Ищем PID как последний элемент, содержащий только цифры
        parts = line.split()
        for p in reversed(parts):
            try:
                pid = int(p)
                os.kill(pid, 9)
                time.sleep(0.5)
                log("Killed old PID %d" % pid)
                break
            except ValueError:
                continue
            except Exception as e:
                log("Could not kill PID %d: %s" % (pid, e))
except Exception as e:
    log("Port check error (non-fatal): %s" % e)

# ─── 3. Запустить сервер в фоне ─────────────────────
server_py = os.path.join(PROJECT_ROOT, 'server.py')
log("Starting MedDoc server...")

env = os.environ.copy()
env["MEDDOC_LAUNCHED"] = "1"
proc = subprocess.Popen(
    [PYTHON, '-u', server_py],
    cwd=PROJECT_ROOT,
    env=env,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,
)

# ─── 4. Подождать и проверить ───────────────────────
log("Waiting for server...")
for i in range(10):  # up to 10 seconds
    time.sleep(1)
    try:
        r = urllib.request.urlopen('http://%s:%d/api/status' % (HOST, PORT), timeout=2)
        st = json.loads(r.read().decode('utf-8'))
        log("Server started successfully!")
        log("  Status: initialized=%s, unlocked=%s" % (st.get("initialized"), st.get("unlocked")))
        break
    except Exception:
        if i == 9:
            log("[FAIL] Server did not start within 10 seconds.")
            log("  Try running manually: \"%s\" server.py" % PYTHON)
            sys.exit(1)
else:
    log("[FAIL] Unknown error during startup.")
    sys.exit(1)

# ─── 5. Открыть браузер ─────────────────────────────
try:
    import webbrowser, random
    # Cache-busting query param to bypass stale cached HTML
    cache_buster = random.randint(10000, 99999)
    webbrowser.open('http://%s:%d?v=%d' % (HOST, PORT, cache_buster))
    log("Browser opened.")
except Exception as e:
    log("Could not open browser: %s (manual: http://%s:%d)" % (e, HOST, PORT))

log("Done. MedDoc is running at http://%s:%d" % (HOST, PORT))
