"""
Обработка документов OCR — определяет тип файла и запускает нужный движок.
Поддерживает EasyOCR, Tesseract, гибридный режим.
"""

import os
import json
import logging

log = logging.getLogger(__name__)

SETTINGS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings.json")


def get_ocr_engine() -> str:
    """Получить выбранный OCR-движок из настроек."""
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            settings = json.load(f)
            return settings.get("ocr_engine", "easyocr")
    except (FileNotFoundError, json.JSONDecodeError):
        return "easyocr"


def process_document(
    file_path: str,
    file_ext: str,
    progress_callback=None,
    dpi: int = 150,
    engine: str | None = None,
) -> dict:
    """Распознать текст документа выбранным движком.

    Args:
        file_path: Путь к временному файлу (расшифрованному).
        file_ext: Расширение файла ('pdf', 'png', 'jpg', 'jpeg').
        progress_callback: Функция (page, total) для прогресса.
        dpi: Разрешение рендеринга PDF (150-200 для качества, 72 для скорости).
        engine: 'easyocr', 'tesseract', 'hybrid' или None (из настроек).

    Returns:
        dict с ключами: text (str), method (str), pages (list[str])
    """
    if engine is None:
        engine = get_ocr_engine()

    ext = file_ext.lower()
    text = ""
    pages = []
    method = "unknown"

    if engine == "tesseract":
        method = _run_tesseract(file_path, ext, progress_callback, dpi)
        text = method.get("text", "")
        pages = method.get("pages", [])
        method_name = method.get("method", "tesseract")
    elif engine == "hybrid":
        # Сначала Tesseract (быстрый), если мало текста — EasyOCR
        # Порог 500 символов: если Tesseract выдал меньше — качество плохое
        result_tess = _run_tesseract(file_path, ext, progress_callback, dpi)
        text_tess = result_tess.get("text", "").strip()
        if len(text_tess) > 500:
            text = text_tess
            pages = result_tess.get("pages", [])
            method_name = "hybrid_tesseract"
        else:
            log.info("Tesseract gave little text (%d chars), falling back to EasyOCR", len(text_tess))
            result_easy = _run_easyocr(file_path, ext, progress_callback, dpi)
            text = result_easy.get("text", "")
            pages = result_easy.get("pages", [])
            method_name = "hybrid_easyocr"
    else:
        # EasyOCR (по умолчанию)
        result_easy = _run_easyocr(file_path, ext, progress_callback, dpi)
        text = result_easy.get("text", "")
        pages = result_easy.get("pages", [])
        method_name = result_easy.get("method", "easyocr")

    return {
        "text": text,
        "method": method_name,
        "pages": pages,
    }


def _run_easyocr(file_path: str, ext: str, progress_callback=None, dpi: int = 150) -> dict:
    """Запустить EasyOCR."""
    text = ""
    pages = []
    method = "easyocr_fallback"

    if ext == "pdf":
        try:
            from .ocr_ai import ocr_pdf_ai
            text, pages = ocr_pdf_ai(file_path, progress_callback=progress_callback, dpi=dpi)
            method = "easyocr_pdf"
        except ImportError:
            log.warning("EasyOCR not available")
            if progress_callback:
                progress_callback(1, 1)
    elif ext in ("png", "jpg", "jpeg", "tiff", "bmp"):
        try:
            from .ocr_ai import ocr_image_ai
            text = ocr_image_ai(file_path)
            method = "easyocr_image"
            if progress_callback:
                progress_callback(1, 1)
        except ImportError:
            log.warning("EasyOCR not available")
    else:
        log.warning("Unsupported file type: %s", ext)

    return {"text": text, "method": method, "pages": pages}


def _run_tesseract(file_path: str, ext: str, progress_callback=None, dpi: int = 150) -> dict:
    """Запустить Tesseract OCR."""
    text = ""
    pages = []
    method = "tesseract_fallback"

    try:
        from .ocr_tesseract import ocr_image as tess_image, ocr_pdf as tess_pdf

        if ext == "pdf":
            text, pages = tess_pdf(file_path, progress_callback=progress_callback, dpi=dpi)
            method = "tesseract_pdf"
        elif ext in ("png", "jpg", "jpeg", "tiff", "bmp"):
            text = tess_image(file_path)
            method = "tesseract_image"
            if progress_callback:
                progress_callback(1, 1)
        else:
            log.warning("Unsupported file type: %s", ext)
    except ImportError:
        log.warning("Tesseract module not available")
        if progress_callback:
            progress_callback(1, 1)

    return {"text": text, "method": method, "pages": pages}
