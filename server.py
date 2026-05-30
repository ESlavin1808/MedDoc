"""
MedDoc Server — FastAPI-бэкенд для локального веб-приложения.
Заменяет PyWry-слой на полноценный HTTP + WebSocket.
"""

import os
import sys
import json
import uuid
import logging
import threading
import asyncio
import zipfile
import io
from pathlib import Path
from datetime import datetime

# ─── Регистрируем корень проекта для импорта app.* ───
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, UploadFile, File, Form, Body, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from app import crypto, database
from app.ocr import process_document
from app.nlp import extract_entities, extract_summary, extract_metadata
from app.users import UserManager

# ─── Настройки ─────────────────────────────────────────

DATA_DIR = PROJECT_ROOT / "data"
crypto.set_data_dir(str(DATA_DIR))

# Определяем Python: предпочитаем портативный venv
_VENV_PY = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
if _VENV_PY.exists():
    os.environ["MEDDOC_PYTHON"] = str(_VENV_PY)
else:
    os.environ["MEDDOC_PYTHON"] = sys.executable

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
    handlers=[
        logging.FileHandler(str(PROJECT_ROOT / "meddoc.log"), encoding="utf-8", mode="a"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger(__name__)

# ─── Состояние приложения ──────────────────────────────

user_databases: dict[str, "database.Database"] = {}
current_user: dict | None = None  # {"id":..., "username":..., "role":...}
data_key: bytes | None = None
ocr_in_progress: set[str] = set()
ws_clients: set[WebSocket] = set()
app_unlocked: bool = False
recovery_code: str = ""
user_manager: UserManager | None = None
_main_loop: asyncio.AbstractEventLoop | None = None  # главный event-loop для фоновых потоков


def get_user_manager() -> UserManager:
    global user_manager
    if user_manager is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        user_manager = UserManager(str(DATA_DIR))
    return user_manager


def get_db() -> database.Database:
    """База данных текущего пользователя. Если пользователь не выбран — системная."""
    uid = current_user["id"] if current_user else "_system"
    if uid not in user_databases:
        user_dir = os.path.join(str(DATA_DIR), uid)
        os.makedirs(user_dir, exist_ok=True)
        user_databases[uid] = database.Database(user_dir)
    return user_databases[uid]


# ─── FastAPI ────────────────────────────────────────────

app = FastAPI(title="MedDoc", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── WebSocket helpers ─────────────────────────────────

async def ws_broadcast(event: str, data: dict):
    """Отправить событие всем подключённым WebSocket-клиентам."""
    global ws_clients
    msg = json.dumps({"event": event, "data": data}, ensure_ascii=False, default=str)
    dead = set()
    for ws in ws_clients:
        try:
            await ws.send_text(msg)
        except Exception:
            dead.add(ws)
    ws_clients -= dead


def sync_ws_broadcast(event: str, data: dict):
    """Синхронная отправка через WebSocket (из фонового потока).
    Использует сохранённый главный event-loop."""
    global _main_loop
    if _main_loop and _main_loop.is_running():
        asyncio.run_coroutine_threadsafe(
            ws_broadcast(event, data), _main_loop
        )


# ─── API: Статус и аутентификация ──────────────────────

@app.get("/api/status")
async def get_status():
    um = get_user_manager()
    return {
        "initialized": um.user_count() > 0,
        "unlocked": app_unlocked,
        "current_user": current_user,
    }


@app.post("/api/auth/register")
async def register(data: dict):
    """Регистрация нового пользователя (username + PIN). Первый = admin."""
    global current_user, data_key, app_unlocked, recovery_code, DATA_DIR
    username = data.get("username", "").strip()
    pin = data.get("pin", "")

    if len(username) < 2:
        raise HTTPException(400, "Имя должно быть минимум 2 символа")
    if len(pin) < 4:
        raise HTTPException(400, "ПИН должен быть минимум 4 символа")

    um = get_user_manager()
    is_first = um.user_count() == 0

    # Первый пользователь — admin. Создаём мастер-пароль в crypto для совместимости
    if is_first:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        pw_hash = crypto.hash_password(pin)
        crypto.save_password_hash(pw_hash)
        global data_key
        data_key = crypto.derive_key(pin)
        recovery_code = crypto.generate_recovery_code()
        crypto.save_recovery_code(recovery_code)

    try:
        user = um.register(username, pin)
    except ValueError as e:
        raise HTTPException(400, str(e))

    # Если первый пользователь — он уже admin, логиним сразу
    if is_first:
        current_user = user
        app_unlocked = True
    else:
        # После регистрации тоже логиним
        logged = um.login(username, pin)
        if logged:
            current_user = dict(logged)
            app_unlocked = True
            data_key = crypto.derive_key(pin)

    documents = get_db().get_all_documents()
    resp = {"ok": True, "user": user, "documents": documents}
    if is_first:
        resp["recovery_code"] = recovery_code
    return resp


@app.post("/api/auth/login")
async def login(data: dict):
    """Вход: username + PIN."""
    global current_user, data_key, app_unlocked
    username = data.get("username", "").strip()
    pin = data.get("pin", "")

    um = get_user_manager()
    logged = um.login(username, pin)
    if not logged:
        raise HTTPException(403, "Неверное имя пользователя или ПИН")

    current_user = dict(logged)
    app_unlocked = True
    data_key = crypto.derive_key(pin)

    documents = get_db().get_all_documents()
    return {"ok": True, "user": current_user, "documents": documents}


@app.post("/api/auth/logout")
async def logout():
    """Выход (заблокировать)."""
    global current_user, data_key, app_unlocked
    current_user = None
    data_key = None
    app_unlocked = False
    return {"ok": True}


@app.get("/api/auth/me")
async def auth_me():
    """Информация о текущем пользователе."""
    if not app_unlocked or current_user is None:
        raise HTTPException(401, "Не авторизован")
    return {"user": current_user}


@app.get("/api/auth/users")
async def list_users():
    """Список пользователей (для экрана входа и админ-панели)."""
    um = get_user_manager()
    return {"users": um.get_all_users()}


@app.delete("/api/auth/users/{user_id}")
async def delete_user(user_id: str):
    """Удалить пользователя (только admin)."""
    if not app_unlocked or not current_user or current_user.get("role") != "admin":
        raise HTTPException(403, "Только администратор")
    if user_id == current_user["id"]:
        raise HTTPException(400, "Нельзя удалить себя")
    um = get_user_manager()
    ok = um.delete_user(user_id)
    if not ok:
        raise HTTPException(404, "Пользователь не найден или admin")
    return {"ok": True}


# ─── API: Документы ────────────────────────────────────

@app.get("/api/documents")
async def list_documents():
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    return {"documents": get_db().get_all_documents()}


@app.get("/api/documents/search")
async def search_documents(q: str = ""):
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    if q.strip():
        docs = get_db().search_documents(q)
    else:
        docs = get_db().get_all_documents()
    return {"documents": docs}


@app.get("/api/statistics")
async def get_statistics():
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    return get_db().get_statistics()


@app.post("/api/upload")
async def upload_document(file: UploadFile = File(...)):
    """Загрузить документ — расшифрованный файл шифруется и сохраняется."""
    if not app_unlocked or data_key is None:
        raise HTTPException(401, "Приложение заблокировано")

    try:
        contents = await file.read()
        log.info("Upload: file=%s size=%d", file.filename, len(contents))

        doc_id = uuid.uuid4().hex[:12]
        ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
        enc_path = DATA_DIR / f"{doc_id}.enc"

        encrypted = crypto.encrypt_file(contents, data_key)
        enc_path.write_bytes(encrypted)
        log.info("  encrypted to %s (%d bytes)", enc_path, len(encrypted))

        doc = get_db().add_document({
            "id": doc_id,
            "file_name": file.filename or "unknown",
            "file_type": ext,
            "file_size": len(contents),
            "file_path": str(enc_path),
        })

        await ws_broadcast("document-added", {"document": doc})
        return {"ok": True, "document": doc}
    except Exception as e:
        log.error("Upload error: %s", e, exc_info=True)
        raise HTTPException(500, f"Ошибка загрузки: {str(e)}")


@app.put("/api/documents/{doc_id}")
async def update_document(doc_id: str, request: Request):
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "Неверный JSON в теле запроса")
    if not data:
        raise HTTPException(400, "Пустое тело запроса")
    try:
        allowed = {"doc_type", "doc_date", "patient", "doctor", "clinic", "note", "ocr_text", "nlp_entities", "nlp_summary", "doctor_spec", "starred", "tags"}
        updates = {k: data[k] for k in data if k in allowed}
        if not updates:
            raise HTTPException(400, "Нет полей для обновления")
        log.info("Update doc %s: %s", doc_id, updates)
        get_db().update_document(doc_id, updates)
        doc = get_db().get_document(doc_id)
        await ws_broadcast("document-updated", {"document": doc})
        return {"ok": True, "document": doc}
    except HTTPException:
        raise
    except Exception as e:
        log.error("Update doc error: %s", e, exc_info=True)
        raise HTTPException(500, f"Ошибка сохранения: {str(e)}")


@app.delete("/api/documents/{doc_id}")
async def delete_document(doc_id: str):
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    doc = get_db().get_document(doc_id)
    if doc and doc.get("file_path"):
        try:
            os.unlink(doc["file_path"])
        except OSError:
            pass
    get_db().delete_document(doc_id)
    await ws_broadcast("document-deleted", {"doc_id": doc_id})
    return {"ok": True}


@app.get("/api/documents/{doc_id}/preview")
async def preview_document(doc_id: str):
    """Предпросмотр документа — расшифровка и конвертация в base64."""
    if not app_unlocked or data_key is None:
        raise HTTPException(401, "Приложение заблокировано")

    doc = get_db().get_document(doc_id)
    if not doc or not doc.get("file_path"):
        raise HTTPException(404, "Документ не найден")

    file_path = doc["file_path"]
    if not os.path.exists(file_path):
        raise HTTPException(404, "Файл не найден на диске")

    with open(file_path, "rb") as f:
        encrypted = f.read()
    raw = crypto.decrypt_file(encrypted, data_key)

    ext = doc.get("file_type", "").lower()
    import base64 as b64
    from io import BytesIO

    if ext == "pdf":
        try:
            import pdfplumber
            from PIL import Image
            pages = []
            with pdfplumber.open(BytesIO(raw)) as pdf:
                for i, page in enumerate(pdf.pages[:50]):
                    img = page.to_image(resolution=100)
                    buf = BytesIO()
                    img.save(buf, format="PNG")
                    b64_img = b64.b64encode(buf.getvalue()).decode("utf-8")
                    pages.append(f"data:image/png;base64,{b64_img}")
            return {"pages": pages, "total": len(pages), "file_type": "pdf"}
        except Exception as e:
            log.warning("PDF preview failed: %s", e)
            return {"error": str(e)}
    elif ext in ("png", "jpg", "jpeg", "bmp", "tiff"):
        b64_data = b64.b64encode(raw).decode("utf-8")
        mime = f"image/{ext.replace('jpg', 'jpeg')}"
        return {"pages": [f"data:{mime};base64,{b64_data}"], "total": 1, "file_type": "image"}
    else:
        return {"error": f"Неподдерживаемый формат: {ext}"}


# ─── API: Миниатюры ────────────────────────────────

@app.get("/api/documents/{doc_id}/thumbnail")
async def get_thumbnail(doc_id: str):
    """Миниатюра первой страницы документа (PNG, ~200px)."""
    if not app_unlocked or data_key is None:
        raise HTTPException(401, "Приложение заблокировано")

    doc = get_db().get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Документ не найден")

    # Проверяем кэшированную миниатюру
    thumb_dir = DATA_DIR / "thumbnails"
    thumb_dir.mkdir(exist_ok=True)
    thumb_path = thumb_dir / f"{doc_id}.png"
    if thumb_path.exists():
        return Response(thumb_path.read_bytes(), media_type="image/png")

    ext = doc.get("file_type", "").lower()
    raw = crypto.decrypt_file(doc["file_path"], data_key)

    try:
        from io import BytesIO
        from PIL import Image

        thumb_size = (200, 280)

        if ext == "pdf":
            import pdfplumber
            with pdfplumber.open(BytesIO(raw)) as pdf:
                if pdf.pages:
                    page = pdf.pages[0]
                    # Рендерим в небольшом разрешении
                    img = page.to_image(resolution=72)
                    pil_img = img.original.convert("RGB")
                    pil_img.thumbnail(thumb_size, Image.LANCZOS)
                    thumb_path.parent.mkdir(exist_ok=True)
                    pil_img.save(thumb_path, "PNG")
                    return Response(thumb_path.read_bytes(), media_type="image/png")
        elif ext in ("png", "jpg", "jpeg", "bmp", "tiff"):
            pil_img = Image.open(BytesIO(raw))
            pil_img.thumbnail(thumb_size, Image.LANCZOS)
            # Сохраняем как PNG
            pil_img.save(thumb_path, "PNG")
            return Response(thumb_path.read_bytes(), media_type="image/png")
    except Exception as e:
        log.warning("Thumbnail failed for %s: %s", doc_id, e)

    # Если не получилось — возвращаем заглушку
    raise HTTPException(404, "Не удалось создать миниатюру")


# ─── API: Разделение PDF ──────────────────────────

@app.post("/api/documents/{doc_id}/split")
async def split_pdf(doc_id: str):
    """Разделить многостраничный PDF на отдельные документы (по страницам)."""
    if not app_unlocked or data_key is None:
        raise HTTPException(401, "Приложение заблокировано")

    doc = get_db().get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Документ не найден")

    ext = doc.get("file_type", "").lower()
    if ext != "pdf":
        raise HTTPException(400, "Только PDF можно разделить")

    raw = crypto.decrypt_file(doc["file_path"], data_key)

    import uuid
    from io import BytesIO
    import pdfplumber
    from PIL import Image

    try:
        with pdfplumber.open(BytesIO(raw)) as pdf:
            total = len(pdf.pages)
            if total <= 1:
                return {"ok": False, "message": "PDF содержит только одну страницу"}

            created = []
            for i, page in enumerate(pdf.pages):
                # Рендерим страницу в PNG
                img = page.to_image(resolution=150)
                pil_img = img.original.convert("RGB")
                buf = BytesIO()
                pil_img.save(buf, format="PNG")
                page_data = buf.getvalue()

                # Создаём новый документ
                new_id = uuid.uuid4().hex[:12]
                enc_path = DATA_DIR / f"{new_id}.enc"
                encrypted = crypto.encrypt_file(page_data, data_key)
                enc_path.write_bytes(encrypted)

                new_doc = get_db().add_document({
                    "id": new_id,
                    "file_name": f"{doc['file_name']} — стр. {i+1}",
                    "file_type": "png",
                    "file_size": len(page_data),
                    "file_path": str(enc_path),
                    "doc_type": doc.get("doc_type", "analysis"),
                    "doc_date": doc.get("doc_date", ""),
                    "patient": doc.get("patient", ""),
                    "doctor": doc.get("doctor", ""),
                    "note": f"Страница {i+1} из {total}",
                })
                created.append(new_doc)

                # WebSocket оповещение
                asyncio.create_task(ws_broadcast("document-added", {"document": new_doc}))

            # Помечаем исходный документ
            get_db().update_document(doc_id, {"note": f"Разделён на {total} страниц"})

            return {"ok": True, "message": f"PDF разделён на {total} страниц", "total": total, "created": len(created)}
    except Exception as e:
        log.error("Split PDF failed: %s", e, exc_info=True)
        raise HTTPException(500, f"Ошибка разделения: {str(e)}")


# ─── API: Экспорт базы ──────────────────────────────

@app.get("/api/export")
async def export_data():
    """Скачать все данные текущего пользователя как ZIP-архив."""
    if not app_unlocked or current_user is None:
        raise HTTPException(401, "Приложение заблокировано")

    uid = current_user["id"]
    user_dir = DATA_DIR / uid
    if not user_dir.exists():
        raise HTTPException(404, "Нет данных для экспорта")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        # Добавляем файлы пользователя
        for f in user_dir.iterdir():
            if f.is_file():
                zf.write(f, f"{uid}/{f.name}")
        # Добавляем users.db (без паролей — только мета)
        users_db = DATA_DIR / "users.db"
        if users_db.exists():
            zf.write(users_db, "users.db")
        # README
        readme = PROJECT_ROOT / "README.md"
        if readme.exists():
            zf.write(readme, "README.txt")

    data = buf.getvalue()
    return Response(
        content=data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="meddoc_backup_{uid}_{datetime.now().strftime("%Y%m%d")}.zip"',
            "Content-Length": str(len(data)),
        },
    )


# ─── API: Импорт архива ─────────────────────────────

@app.post("/api/import")
async def import_data(file: UploadFile = File(...)):
    """Импортировать ZIP-архив с данными."""
    if not app_unlocked or current_user is None:
        raise HTTPException(401, "Приложение заблокировано")

    uid = current_user["id"]
    user_dir = DATA_DIR / uid
    user_dir.mkdir(parents=True, exist_ok=True)

    contents = await file.read()
    if not contents:
        raise HTTPException(400, "Пустой файл")

    try:
        imported = {"documents": 0, "errors": 0}
        with zipfile.ZipFile(io.BytesIO(contents)) as zf:
            # Проверяем структуру архива
            names = zf.namelist()
            # Ищем .enc файлы внутри папки пользователя
            enc_files = [n for n in names if n.endswith(".enc")]
            db_files = [n for n in names if n.endswith(".db")]

            if not enc_files:
                raise HTTPException(400, "Архив не содержит файлов документов (.enc)")

            # Извлекаем .enc файлы в папку пользователя
            for name in enc_files:
                try:
                    data = zf.read(name)
                    # Берём только имя файла (без пути)
                    fname = os.path.basename(name)
                    dst = user_dir / fname
                    dst.write_bytes(data)
                    imported["documents"] += 1
                except Exception as e:
                    log.warning("Import error for %s: %s", name, e)
                    imported["errors"] += 1

            # Если есть meddoc_*.db — копируем
            for name in db_files:
                if "meddoc" in name or name == "users.db":
                    try:
                        data = zf.read(name)
                        fname = os.path.basename(name)
                        dst = user_dir / fname
                        dst.write_bytes(data)
                    except Exception as e:
                        log.warning("Import DB error: %s", e)

        # Перезагружаем базу данных пользователя
        if uid in user_databases:
            del user_databases[uid]
        get_db()  # заново создаст подключение

        return {
            "ok": True,
            "message": f"Импортировано {imported['documents']} документов",
            "imported": imported,
        }
    except zipfile.BadZipFile:
        raise HTTPException(400, "Файл не является ZIP-архивом")
    except HTTPException:
        raise
    except Exception as e:
        log.error("Import failed: %s", e, exc_info=True)
        raise HTTPException(500, f"Ошибка импорта: {str(e)}")


# ─── API: OCR ──────────────────────────────────────────

@app.post("/api/documents/{doc_id}/ocr")
async def start_ocr(doc_id: str):
    """Запустить OCR для документа в фоновом потоке."""
    if not app_unlocked or data_key is None:
        raise HTTPException(401, "Приложение заблокировано")

    if doc_id in ocr_in_progress:
        return {"ok": False, "error": "Распознавание уже выполняется"}

    doc = get_db().get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Документ не найден")

    ocr_in_progress.add(doc_id)

    # Запускаем в фоне
    thread = threading.Thread(
        target=_run_ocr,
        args=(doc_id,),
        daemon=True,
    )
    thread.start()

    return {"ok": True, "message": "OCR запущен"}


def _run_ocr(doc_id: str):
    """Фоновый OCR-воркер."""
    try:
        doc = get_db().get_document(doc_id)
        if not doc or not doc.get("file_path"):
            sync_ws_broadcast("ocr-error", {"doc_id": doc_id, "error": "Документ не найден"})
            return

        file_path = doc["file_path"]
        if not os.path.exists(file_path):
            sync_ws_broadcast("ocr-error", {"doc_id": doc_id, "error": "Файл не найден"})
            return

        with open(file_path, "rb") as f:
            encrypted = f.read()
        raw = crypto.decrypt_file(encrypted, data_key)
        ext = doc.get("file_type", "").lower()

        tmp_path = DATA_DIR / f"ocr_{doc_id}.{ext}"
        try:
            tmp_path.write_bytes(raw)

            # Параметры OCR
            ocr_dpi = 150  # 150-200 для качества, 72 для скорости

            # Выбранный движок OCR
            ocr_engine = "easyocr"
            try:
                if SETTINGS_FILE.exists():
                    s = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                    ocr_engine = s.get("ocr_engine", "easyocr")
            except Exception:
                pass

            # Оцениваем количество страниц
            total_est = 1
            if ext == "pdf":
                try:
                    import pdfplumber
                    from io import BytesIO
                    with pdfplumber.open(BytesIO(raw)) as pdf:
                        total_est = len(pdf.pages)
                except Exception:
                    total_est = 1

            # Загружаем EasyOCR модель, если нужна
            if ocr_engine in ("easyocr", "hybrid"):
                sync_ws_broadcast("ocr-status", {
                    "doc_id": doc_id,
                    "status": "loading",
                    "message": f"⏳ Загрузка модели OCR {ocr_dpi} DPI... (стр. 1 из {total_est})",
                })
                try:
                    from app.ocr_ai import get_reader as get_ocr_reader
                    get_ocr_reader("ru")
                except ImportError:
                    log.warning("EasyOCR not installed — skipping model load")
                except Exception as e:
                    log.warning("EasyOCR init error: %s", e)
            else:
                sync_ws_broadcast("ocr-status", {
                    "doc_id": doc_id,
                    "status": "loading",
                    "message": f"⏳ Tesseract: распознавание... (стр. 1 из {total_est})",
                })

            # Прогресс-колбэк
            def on_progress(page, total):
                msg = f"⏳ Распознавание: стр. {page} из {total}..."
                log.info("OCR progress doc=%s page=%d/%d", doc_id, page, total)
                sync_ws_broadcast("ocr-progress", {
                    "doc_id": doc_id, "page": page, "total": total, "message": msg,
                })
                get_db().update_document(doc_id, {"note": msg})

            result = process_document(str(tmp_path), ext, progress_callback=on_progress, dpi=ocr_dpi, engine=ocr_engine)
            text = result.get("text", "")

            # Сохраняем результат
            get_db().update_document(doc_id, {
                "ocr_text": text,
                "note": f"📝 Текст распознан ({len(text)} симв.)",
            })

            # NLP — извлечение сущностей
            if text.strip():
                try:
                    sync_ws_broadcast("ocr-status", {
                        "doc_id": doc_id,
                        "status": "nlp",
                        "message": "🧠 Извлечение сущностей...",
                    })
                    entities = extract_entities(text)
                    summary = extract_summary(text)
                    log.info("NLP doc=%s entities=%s", doc_id, entities)
                    get_db().update_document(doc_id, {
                        "nlp_entities": json.dumps(entities, ensure_ascii=False),
                        "nlp_summary": summary,
                    })
                except Exception as e:
                    log.warning("NLP error for doc %s: %s", doc_id, e)

            # ─── Метаданные: автозаполнение карточки ─────────
            if text.strip():
                try:
                    metadata = extract_metadata(text)
                    log.info("Metadata for doc %s: %s", doc_id, metadata)
                    # Получаем текущий документ
                    cur = get_db().get_document(doc_id)
                    meta_updates = {}
                    field_map = {
                        "doc_type": "doc_type",
                        "doc_date": "doc_date",
                        "patient": "patient",
                        "doctor": "doctor",
                        "clinic": "clinic",
                    }
                    for src, dst in field_map.items():
                        val = metadata.get(src)
                        if val and not cur.get(dst):
                            meta_updates[dst] = val
                    if meta_updates:
                        get_db().update_document(doc_id, meta_updates)
                        log.info("Auto-filled doc %s: %s", doc_id, meta_updates)

                    # Улучшаем заметку: добавляем тип, дату, сводку
                    note_parts = []
                    doc_type_label = {"analysis":"📊 Анализ","examination":"🔬 Обследование","diagnosis":"📋 Заключение","prescription":"💊 Рецепт"}
                    if meta_updates.get("doc_type"):
                        note_parts.append(doc_type_label.get(meta_updates["doc_type"], meta_updates["doc_type"]))
                    if meta_updates.get("doc_date"):
                        note_parts.append(f"📅 {meta_updates['doc_date']}")
                    if meta_updates.get("patient"):
                        note_parts.append(f"👤 {meta_updates['patient']}")
                    if meta_updates.get("clinic"):
                        note_parts.append(f"🏥 {meta_updates['clinic']}")
                    if summary:
                        note_parts.append(f"🧠 {summary}")
                    if note_parts:
                        get_db().update_document(doc_id, {"note": " · ".join(note_parts[:4])})
                except Exception as e:
                    log.warning("Metadata extraction error for doc %s: %s", doc_id, e)

            updated = get_db().get_document(doc_id)
            sync_ws_broadcast("document-updated", {"document": updated})

        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    except Exception as e:
        log.error("OCR worker error: %s", e)
        try:
            get_db().update_document(doc_id, {"note": f"❌ Ошибка: {str(e)[:80]}"})
            updated = get_db().get_document(doc_id)
            sync_ws_broadcast("document-updated", {"document": updated})
        except Exception:
            pass
        sync_ws_broadcast("ocr-error", {"doc_id": doc_id, "error": str(e)})
    finally:
        ocr_in_progress.discard(doc_id)


# ─── API: Настройки LLM и OCR ──────────────────────────

SETTINGS_FILE = PROJECT_ROOT / "settings.json"


def _load_settings() -> dict:
    """Загрузить все настройки из JSON."""
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"url": "http://localhost:11434", "model": "llama3", "key": "", "ocr_engine": "easyocr"}


def _save_settings(data: dict):
    """Сохранить настройки в JSON."""
    current = _load_settings()
    current.update(data)
    SETTINGS_FILE.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_llm_settings() -> dict:
    """Загрузить настройки LLM (совместимость)."""
    s = _load_settings()
    return {"url": s.get("url", "http://localhost:11434"), "model": s.get("model", "llama3"), "key": s.get("key", "")}


def _save_llm_settings(data: dict):
    """Сохранить настройки LLM (совместимость)."""
    _save_settings({k: data[k] for k in ("url", "model", "key") if k in data})


@app.get("/api/settings/llm")
async def get_llm_settings():
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    s = _load_llm_settings()
    # Никогда не отдаём ключ на фронтенд?
    # Отдаём, пользователь сам его вводит
    return s


@app.put("/api/settings/llm")
async def update_llm_settings(request: Request):
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "Неверный JSON")
    _save_llm_settings(data)
    return {"ok": True}


@app.post("/api/settings/llm/test")
async def test_llm_connection(request: Request):
    """Проверить подключение к LLM."""
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "Неверный JSON")

    url = data.get("url", "").rstrip("/")
    model = data.get("model", "llama3")
    api_key = data.get("key", "")

    if not url:
        return {"ok": False, "message": "Укажите адрес сервера"}

    try:
        import httpx
        # Пробуем разные API-форматы
        payload = {"model": model, "prompt": "Hello", "stream": False}
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        # Сначала пробуем Ollama
        test_url = f"{url}/api/generate"
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(test_url, json=payload, headers=headers)
            if r.status_code == 200:
                return {"ok": True, "message": f"✅ Подключение к {model} успешно"}

        # Если не сработало, пробуем OpenAI-совместимый
        test_url = f"{url}/v1/chat/completions"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Hello"}],
            "max_tokens": 5,
        }
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(test_url, json=payload, headers=headers)
            if r.status_code == 200:
                return {"ok": True, "message": f"✅ Подключение к {model} успешно"}

        return {"ok": False, "message": f"HTTP {r.status_code}: {r.text[:100]}"}
    except ImportError:
        return {"ok": False, "message": "httpx не установлен"}
    except Exception as e:
        return {"ok": False, "message": str(e)[:80]}


# ─── API: Настройки движка OCR ─────────────────────────

@app.get("/api/settings/ocr-engine")
async def get_ocr_engine_setting():
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    s = _load_settings()
    return {"ocr_engine": s.get("ocr_engine", "easyocr")}


@app.put("/api/settings/ocr-engine")
async def update_ocr_engine_setting(request: Request):
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "Неверный JSON")
    engine = data.get("ocr_engine", "easyocr")
    if engine not in ("easyocr", "tesseract", "hybrid"):
        raise HTTPException(400, "Неверный движок: easyocr, tesseract или hybrid")
    _save_settings({"ocr_engine": engine})
    return {"ok": True, "ocr_engine": engine}


# ─── API: Установка OCR ─────────────────────────────

OCR_INSTALL_STATUS = {"status": "idle", "message": ""}

@app.get("/api/settings/ocr-status")
async def get_ocr_install_status():
    """Проверить, установлен ли EasyOCR, и статус установки."""
    installed = False
    try:
        import easyocr
        installed = True
    except ImportError:
        pass
    return {
        "installed": installed,
        "install_status": OCR_INSTALL_STATUS.get("status", "idle"),
        "install_message": OCR_INSTALL_STATUS.get("message", ""),
    }


@app.post("/api/settings/install-ocr")
async def install_ocr():
    """Установить EasyOCR через pip (фоновый процесс)."""
    if OCR_INSTALL_STATUS["status"] == "installing":
        return {"ok": False, "message": "Установка уже выполняется"}

    OCR_INSTALL_STATUS["status"] = "installing"
    OCR_INSTALL_STATUS["message"] = "Запуск установки..."

    def _do_install():
        import subprocess, sys, os
        log.info("Starting EasyOCR installation...")
        OCR_INSTALL_STATUS["message"] = "Установка EasyOCR (может занять 5-15 минут)..."
        try:
            python = os.environ.get("MEDDOC_PYTHON", sys.executable)
            result = subprocess.run(
                [python, "-m", "pip", "install", "easyocr"],
                capture_output=True, text=True, timeout=900
            )
            if result.returncode == 0:
                OCR_INSTALL_STATUS["status"] = "done"
                OCR_INSTALL_STATUS["message"] = "✅ EasyOCR установлен! Перезапустите приложение."
                log.info("EasyOCR installed successfully")
            else:
                OCR_INSTALL_STATUS["status"] = "error"
                err = result.stderr[-300:] if result.stderr else "Неизвестная ошибка"
                OCR_INSTALL_STATUS["message"] = f"❌ Ошибка: {err}"
                log.error("EasyOCR install failed: %s", result.stderr)
        except subprocess.TimeoutExpired:
            OCR_INSTALL_STATUS["status"] = "error"
            OCR_INSTALL_STATUS["message"] = "❌ Превышено время установки (15 мин)"
        except Exception as e:
            OCR_INSTALL_STATUS["status"] = "error"
            OCR_INSTALL_STATUS["message"] = f"❌ Ошибка: {str(e)}"

    import threading
    t = threading.Thread(target=_do_install, daemon=True)
    t.start()
    return {"ok": True, "message": "Установка запущена"}


# ─── API: AI-запросы к LLM ─────────────────────────────

@app.post("/api/ai/ask")
async def ai_ask(request: Request):
    """Задать вопрос по документу через настроенную LLM."""
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "Неверный JSON")

    doc_id = data.get("doc_id", "")
    question = data.get("question", "").strip()
    if not doc_id or not question:
        return {"ok": False, "message": "Укажите документ и вопрос"}

    doc = get_db().get_document(doc_id)
    if not doc:
        return {"ok": False, "message": "Документ не найден"}

    ocr_text = doc.get("ocr_text", "").strip()
    if not ocr_text:
        return {"ok": False, "message": "Текст документа не распознан. Сначала запустите OCR"}

    settings = _load_llm_settings()
    url = settings.get("url", "").rstrip("/")
    model = settings.get("model", "llama3")
    api_key = settings.get("key", "")

    if not url:
        return {"ok": False, "message": "LLM не настроен. Откройте ⚙️ Настройки"}

    # Промпт для медицинского анализа
    prompt = f"""Ты — медицинский ассистент. Проанализируй текст медицинского документа и ответь на вопрос пользователя.

Текст документа:
{ocr_text[:8000]}

Вопрос пользователя: {question}

Ответь кратко, по делу, на русском языке."""

    try:
        import httpx
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        # Пробуем Ollama-формат
        ollama_payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.3, "num_predict": 1024},
        }

        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(f"{url}/api/generate", json=ollama_payload, headers=headers)
            if r.status_code == 200:
                result = r.json()
                answer = result.get("response", "")
                if answer:
                    return {"ok": True, "answer": answer.strip()}

        # Если не сработало — пробуем OpenAI-формат
        openai_payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": "Ты — медицинский ассистент. Отвечай кратко и по делу на русском."},
                {"role": "user", "content": f"Текст документа:\n{ocr_text[:8000]}\n\nВопрос: {question}"},
            ],
            "max_tokens": 1024,
            "temperature": 0.3,
        }

        r = await client.post(f"{url}/v1/chat/completions", json=openai_payload, headers=headers)
        if r.status_code == 200:
            result = r.json()
            answer = result.get("choices", [{}])[0].get("message", {}).get("content", "")
            if answer:
                return {"ok": True, "answer": answer.strip()}

        return {"ok": False, "message": f"Ошибка LLM: HTTP {r.status_code}"}
    except ImportError:
        return {"ok": False, "message": "httpx не установлен"}
    except Exception as e:
        return {"ok": False, "message": str(e)[:100]}


# ─── WebSocket для живых обновлений ────────────────────



@app.post("/api/normalize-names")
async def normalize_names():
    """Пройти все документы и нормализовать ФИО пациентов/врачей к формату Фамилия И.О."""
    if not app_unlocked:
        raise HTTPException(401, "Приложение заблокировано")
    try:
        from app.nlp import normalize_name
        db = get_db()
        docs = db.get_all_documents()
        updated = 0
        for doc in docs:
            updates = {}
            pat = doc.get("patient", "")
            if pat and pat != normalize_name(pat):
                updates["patient"] = normalize_name(pat)
            doc2 = doc.get("doctor", "")
            if doc2 and doc2 != normalize_name(doc2):
                updates["doctor"] = normalize_name(doc2)
            if updates:
                db.update_document(doc["id"], updates)
                updated += 1
        return {"ok": True, "updated": updated}
    except Exception as e:
        raise HTTPException(500, f"Ошибка нормализации: {str(e)}")

@app.on_event("startup")
async def _startup():
    """Захватываем главный event-loop при старте."""
    global _main_loop
    _main_loop = asyncio.get_running_loop()
    log.info("Main event-loop captured for background threads")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    ws_clients.add(ws)
    try:
        while True:
            # Ждём сообщения (keepalive)
            data = await ws.receive_text()
            if data == "ping":
                await ws.send_text('{"event":"pong"}')
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        ws_clients.discard(ws)


# ─── Статика ───────────────────────────────────────────

@app.get("/favicon.ico")
async def favicon():
    return Response(content="", media_type="image/x-icon")

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = PROJECT_ROOT / "templates" / "index.html"
    if html_path.exists():
        content = html_path.read_text(encoding="utf-8")
        # Inject user buttons DIRECTLY into HTML (no JS needed for initial render)
        try:
            um = get_user_manager()
            users = um.get_all_users()
            import json
            users_json = json.dumps([{"username": u["username"], "role": u["role"]} for u in users], ensure_ascii=False)

            # 1) Set window.__USERS__ for JS functions
            content = content.replace(
                '// ═══════════ STATE ═══════════',
                'window.__USERS__=' + users_json + ';\n// ═══════════ STATE ═══════════',
                1
            )

            # 2) Inject actual user buttons into the userList div
            if users:
                buttons_html = ''
                for u in users:
                    icon = '👑' if u.get('role') == 'admin' else '👤'
                    safe_name = u['username'].replace('\\', '\\\\').replace("'", "\\'")
                    buttons_html += '      <button class="user-btn" onclick="selectUser(\'' + safe_name + '\')">' + icon + ' ' + u['username'] + '</button>\n'
                content = content.replace(
                    '<div id="userList" class="user-list"></div>',
                    '<div id="userList" class="user-list">\n' + buttons_html + '    </div>',
                    1
                )
            else:
                content = content.replace(
                    '<div id="userList" class="user-list"></div>',
                    '<div id="userList" class="user-list"></div>',
                    1
                )
        except Exception as e:
            print(f"[index] User injection error (non-fatal): {e}")
        return HTMLResponse(content=content, headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache", "Expires": "0"})
    return HTMLResponse("<h1>MedDoc</h1><p>templates/index.html не найден</p>")


# ─── Запуск ────────────────────────────────────────────

def main(host="127.0.0.1", port=8742, open_browser=True):
    """Запустить сервер."""
    # Launcher (launcher.py) sets MEDDOC_LAUNCHED to prevent double browser open
    if os.environ.get("MEDDOC_LAUNCHED") == "1":
        open_browser = False
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Инициализируем БД
    get_db()

    log.info("=" * 50)
    log.info("MedDoc Server starting on http://%s:%d", host, port)
    log.info("=" * 50)

    if open_browser:
        import webbrowser
        try:
            webbrowser.open(f"http://{host}:{port}")
        except Exception:
            pass

    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
