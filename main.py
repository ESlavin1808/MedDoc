#!/usr/bin/env python3
"""MedDoc — точка входа для PyInstaller-сборки.

Запускает FastAPI-сервер в фоновом потоке (в том же процессе)
и открывает приложение в браузере/окне.

При закрытии окна/browser --app процесс завершается.
"""
import sys, os, time, webbrowser, subprocess, threading, atexit, signal

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

os.environ['MEDDOC_LAUNCHED'] = '1'

SERVER = None  # will hold the uvicorn server ref


def run_server():
    """Запускает uvicorn-сервер (блокирующий вызов)."""
    global SERVER
    import uvicorn
    from server import app
    config = uvicorn.Config(app, host='127.0.0.1', port=8742, log_level='info')
    SERVER = uvicorn.Server(config)
    SERVER.run()


def wait_for_server(port=8742, timeout=20):
    """Ждёт, пока сервер начнёт отвечать."""
    import urllib.request
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}/api/status', timeout=2)
            return True
        except Exception:
            time.sleep(0.5)
    return False


def open_app():
    """Открывает приложение в отдельном окне."""
    url = 'http://127.0.0.1:8742'

    # 1. pywebview (нативное окно)
    try:
        import webview
        webview.create_window('MedDoc', url, width=1280, height=800, resizable=True)
        webview.start()
        return
    except Exception:
        pass

    # 2. Chrome --app (окно без обвязки)
    chrome_paths = [
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
    ]
    for path in chrome_paths:
        if os.path.isfile(path):
            subprocess.Popen([path, f'--app={url}', '--no-sandbox'])
            return

    # 3. Браузер по умолчанию
    webbrowser.open(url)


def shutdown():
    """Остановка сервера при выходе."""
    global SERVER
    if SERVER:
        try:
            SERVER.should_exit = True
        except Exception:
            pass


if __name__ == '__main__':
    # Для Windows: обработка Ctrl+C
    if sys.platform == 'win32':
        signal.signal(signal.SIGTERM, lambda *a: os._exit(0))

    atexit.register(shutdown)
    
    print('[MedDoc] Starting server...')
    
    t = threading.Thread(target=run_server, daemon=True)
    t.start()
    
    if wait_for_server():
        print(f'[MedDoc] Ready on http://127.0.0.1:8742')
        open_app()
    else:
        print(f'[MedDoc] ERROR: Server did not start!')
        sys.exit(1)
    
    # Держим процесс живым
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        shutdown()
