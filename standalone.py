#!/usr/bin/env python3
"""
MedDoc Standalone — запуск в отдельном окне.

Режимы (по приоритету):
  1. Chrome/Edge --app=  (окно без обвязки браузера)
  2. pywebview          (нативное окно WebView2)
  3. Обычный браузер    (фолбэк)

Использование:
  python standalone.py              # обычный запуск
  python standalone.py --browser    # принудительно браузер
  python standalone.py --debug      # подробный вывод
  python standalone.py --port 8742  # другой порт
"""
import sys, os, time, subprocess, webbrowser, signal

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_ROOT)

DEBUG = '--debug' in sys.argv
FORCE_BROWSER = '--browser' in sys.argv
PORT = 8742
for i, a in enumerate(sys.argv):
    if a == '--port' and i + 1 < len(sys.argv):
        PORT = int(sys.argv[i + 1])

URL = f'http://127.0.0.1:{PORT}'
python = sys.executable
server_py = os.path.join(PROJECT_ROOT, 'server.py')

# Если запущено из системного Python, но есть venv — используем venv
VENV_PYTHON = os.path.join(PROJECT_ROOT, "venv", "Scripts", "python.exe")
if os.path.isfile(VENV_PYTHON) and python != VENV_PYTHON:
    python = VENV_PYTHON


def log(msg):
    if DEBUG:
        print(f'[MedDoc] {msg}')


def kill_port():
    """Убиваем процесс, занявший порт."""
    try:
        r = subprocess.run(
            f'netstat -ano | findstr :{PORT} | findstr LISTENING',
            shell=True, capture_output=True, text=True, timeout=5
        )
        for line in r.stdout.strip().split('\n'):
            if not line.strip():
                continue
            parts = line.strip().split()
            if parts:
                try:
                    pid = int(parts[-1])
                    if pid != 0 and pid != os.getpid():
                        os.kill(pid, signal.SIGTERM)
                        log(f'Killed old PID {pid}')
                except (ValueError, OSError):
                    pass
    except Exception:
        pass
    time.sleep(1)


def server_alive():
    """Проверяет, отвечает ли уже сервер."""
    try:
        r = subprocess.run(
            [python, '-c',
             f'import urllib.request; u=urllib.request.urlopen("http://127.0.0.1:{PORT}/api/status",timeout=2);print(u.read().decode()[:50])'],
            capture_output=True, text=True, timeout=3,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0,
        )
        return r.returncode == 0
    except Exception:
        return False


def start_server():
    """Запускает сервер в фоне, возвращает True при успехе."""
    kill_port()
    env = os.environ.copy()
    env['MEDDOC_LAUNCHED'] = '1'
    proc = subprocess.Popen(
        [python, '-u', server_py],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,
        env=env,
    )
    for i in range(15):
        time.sleep(1)
        try:
            r = subprocess.run(
                [python, '-c',
                 f'import urllib.request; u=urllib.request.urlopen("http://127.0.0.1:{PORT}/api/status",timeout=2);print(u.read().decode()[:50])'],
                capture_output=True, text=True, timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0,
            )
            if r.returncode == 0:
                log(f'Server started, PID={proc.pid}')
                log(f'  Status: {r.stdout.strip()}')
                return True
        except Exception:
            pass
        log(f'  waiting... ({i+1}/15)')
    return False


def find_browser():
    """Ищет Chrome или Edge, возвращает путь к exe или None."""
    candidates = [
        os.path.expandvars(r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe'),
        os.path.expandvars(r'%ProgramFiles%\Google\Chrome\Application\chrome.exe'),
        os.path.expandvars(r'%LocalAppData%\Microsoft\Edge\Application\msedge.exe'),
        os.path.expandvars(r'%LocalAppData%\Google\Chrome\Application\chrome.exe'),
    ]
    for p in candidates:
        expanded = os.path.expandvars(p)
        if os.path.isfile(expanded):
            return expanded
    return None


def open_app_window():
    """Chrome/Edge в режиме --app= (окно без браузерной обвязки)."""
    browser = find_browser()
    if not browser:
        log('Browser not found for --app mode')
        return False
    try:
        subprocess.Popen(
            [browser, f'--app={URL}', '--no-first-run', '--no-default-browser-check'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0,
        )
        log(f'Opened in --app mode: {browser}')
        return True
    except Exception as e:
        log(f'--app mode error: {e}')
        return False


def open_browser():
    """Обычный браузер (фолбэк)."""
    try:
        webbrowser.open(URL)
        log('Opened in browser (fallback)')
    except Exception as e:
        log(f'Browser error: {e}')
        # Финальный фолбэк: cmd start
        try:
            subprocess.run(f'start {URL}', shell=True, timeout=5)
        except Exception:
            pass


# ═══════════ MAIN ═══════════

if __name__ == '__main__':
    print('MedDoc — запуск...')

    server_was_running = server_alive()

    if not server_was_running:
        if not start_server():
            print('Ошибка: не удалось запустить сервер.')
            input('Нажмите Enter для выхода...')
            sys.exit(1)
        print(f'Сервер запущен: {URL}')
    else:
        log('Сервер уже работает, переиспользую.')
        print(f'Сервер уже запущен: {URL}')

    if FORCE_BROWSER:
        open_browser()
        print('Открыто в браузере (--browser)')
        sys.exit(0)

    # 1) Пробуем Chrome/Edge --app
    if open_app_window():
        print('Открыто в отдельном окне')
    else:
        # 2) Пробуем pywebview
        try:
            import webview
            log('Trying pywebview...')
            webview.create_window(
                title='MedDoc — Медицинские документы',
                url=URL,
                width=1280,
                height=800,
                resizable=True,
                min_size=(900, 600),
            )
            log('pywebview window closed.')
        except ImportError:
            log('pywebview not installed, fallback to browser')
            open_browser()
            print('Открыто в браузере')
        except Exception as e:
            log(f'pywebview error: {e}')
            # 3) Финальный фолбэк
            open_browser()
            print('Открыто в браузере')

    # После запуска окна выходим — сервер живёт отдельно
    print('Сервер работает. Окно открыто.')
    print('Для остановки сервера закройте окно или используйте Диспетчер задач.')
    sys.exit(0)
