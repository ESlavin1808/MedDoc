"""
OCR на базе EasyOCR — современная ML-модель.
Быстрее Tesseract, не требует настройки, поддерживает русский.
"""

import os
import threading
import tempfile
import logging

log = logging.getLogger(__name__)

_reader_lock = threading.Lock()
_reader = None


def get_reader(lang: str = "ru") -> object:
    """Синглтон EasyOCR Reader (потокобезопасно)."""
    global _reader
    if _reader is None:
        with _reader_lock:
            if _reader is None:
                import easyocr
                log.info("EasyOCR: creating Reader for lang='%s'", lang)
                _reader = easyocr.Reader(
                    [lang],
                    gpu=False,
                    verbose=False,
                )
                log.info("EasyOCR: Reader ready")
    return _reader


def ocr_image_ai(image_path: str, lang: str = "ru", enhance: bool = True) -> str:
    """Распознать текст на изображении через EasyOCR.

    Args:
        image_path: Путь к изображению.
        lang: Язык ('ru' для русского).
        enhance: Улучшить качество (увеличить, повысить контраст).

    Returns:
        Распознанный текст.
    """
    if not os.path.isfile(image_path):
        return ""

    # Улучшаем качество изображения перед OCR
    if enhance:
        try:
            from PIL import Image, ImageEnhance, ImageFilter
            img = Image.open(image_path)
            w, h = img.size

            # Convert to grayscale for processing + sharpening
            gray = img.convert("L")

            # Gentle sharpening (enhances edges without breaking thin text)
            gray = gray.filter(ImageFilter.SHARPEN)

            # Moderate contrast boost (1.3x - enough to clean, not enough to break)
            enh = ImageEnhance.Contrast(gray)
            gray = enh.enhance(1.3)

            # Upscale only if image is small (< 1200 px on long side)
            if max(w, h) < 1200:
                gray = gray.resize((w * 2, h * 2), Image.LANCZOS)
                log.info("Image upscaled 2x from %dx%d to %dx%d", w, h, w * 2, h * 2)

            gray = gray.convert("RGB")
            gray.save(image_path, "PNG")
        except Exception as e:
            log.warning("Image enhancement failed: %s", e)

    reader = get_reader(lang)
    results = reader.readtext(image_path, paragraph=True)

    lines = []
    for item in results:
        if isinstance(item, list) and len(item) == 2:
            text = item[1].strip()
        else:
            continue
        if text:
            lines.append(text)

    return "\n".join(lines)


def ocr_pdf_ai(pdf_path: str, lang: str = "ru", progress_callback=None, dpi: int = 150) -> tuple[str, list[str]]:
    """Распознать PDF-документ через EasyOCR.

    Конвертирует каждую страницу в PNG, распознаёт EasyOCR.

    Args:
        pdf_path: Путь к PDF-файлу.
        lang: Язык распознавания.
        progress_callback: Функция (page, total).
        dpi: Разрешение рендеринга PDF (150-200 для качества, 72 для скорости).

    Returns:
        (полный_текст, [текст_по_страницам])
    """
    import pdfplumber

    full_text = ""
    pages_text = []

    with pdfplumber.open(pdf_path) as pdf:
        total = len(pdf.pages)
        for i, page in enumerate(pdf.pages):
            if progress_callback:
                progress_callback(i + 1, total)

            img = page.to_image(resolution=dpi)
            tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            tmp_path = tmp.name
            tmp.close()
            try:
                img.save(tmp_path)
                text = ocr_image_ai(tmp_path, lang=lang)
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

            pages_text.append(text)
            full_text += text + "\n\n"

    return full_text.strip(), pages_text
