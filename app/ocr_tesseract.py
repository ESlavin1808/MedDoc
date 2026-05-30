"""
OCR на базе Tesseract (через pytesseract).
Быстрее EasyOCR на CPU, хорошо распознаёт печатный текст.
"""

import os
import tempfile
import logging
from PIL import Image, ImageEnhance, ImageFilter

log = logging.getLogger(__name__)

# Путь к Tesseract
TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
# Путь к tessdata (русский язык)
TESSDATA_PREFIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tessdata")


def _prepare_image(image_path: str) -> str:
    """Улучшить изображение перед Tesseract — мягкая обработка.
    
    Tesseract сам хорошо справляется с бинаризацией (OEM 3),
    не нужно агрессивно обрабатывать изображение.
    """
    from PIL import Image, ImageEnhance, ImageFilter
    img = Image.open(image_path)
    w, h = img.size

    # Конвертируем в серый
    gray = img.convert("L")

    # Мягкое повышение резкости
    gray = gray.filter(ImageFilter.SHARPEN)

    # Лёгкий контраст (1.2x — не разрывает тонкие буквы)
    enh = ImageEnhance.Contrast(gray)
    gray = enh.enhance(1.2)

    # Upscale если мелко
    if max(w, h) < 1200:
        gray = gray.resize((w * 2, h * 2), Image.LANCZOS)
        log.info("Tesseract: image upscaled 2x from %dx%d", w, h)

    out_path = image_path + "_tess.png"
    gray.save(out_path, "PNG")
    return out_path


def ocr_image(image_path: str, lang: str = "rus") -> str:
    """Распознать текст на изображении через Tesseract.

    Args:
        image_path: Путь к изображению.
        lang: Язык ('rus' для русского, 'eng' для английского, 'rus+eng' для обоих).

    Returns:
        Распознанный текст.
    """
    if not os.path.isfile(image_path):
        return ""

    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
    os.environ["TESSDATA_PREFIX"] = TESSDATA_PREFIX

    try:
        # Подготавливаем изображение
        prepared = _prepare_image(image_path)

        # OCR через Tesseract
        custom_config = r'--oem 3 --psm 6'  # PSM 6 = assume uniform block of text
        text = pytesseract.image_to_string(
            prepared,
            lang=lang,
            config=custom_config,
        )

        # Очищаем временный файл
        try:
            os.unlink(prepared)
        except OSError:
            pass

        return text.strip()

    except Exception as e:
        log.error("Tesseract OCR error: %s", e)
        return ""


def ocr_pdf(pdf_path: str, lang: str = "rus", progress_callback=None, dpi: int = 150) -> tuple[str, list[str]]:
    """Распознать PDF-документ через Tesseract.

    Конвертирует каждую страницу в изображение, затем распознаёт.
    """
    import pdfplumber
    from io import BytesIO

    text_pages = []
    combined = []

    with pdfplumber.open(pdf_path) as pdf:
        total = len(pdf.pages)
        for i, page in enumerate(pdf.pages):
            if progress_callback:
                progress_callback(i + 1, total)

            # Конвертируем страницу в изображение
            img = page.to_image(resolution=dpi)
            buf = BytesIO()
            img.save(buf, format="PNG")
            buf.seek(0)

            # Сохраняем во временный файл для OCR
            tmp_img = os.path.join(tempfile.gettempdir(), f"tess_page_{i}.png")
            with open(tmp_img, "wb") as f:
                f.write(buf.read())

            try:
                text = ocr_image(tmp_img, lang=lang)
            finally:
                try:
                    os.unlink(tmp_img)
                except OSError:
                    pass

            text_pages.append(text)
            combined.append(text)

    return "\n".join(combined), text_pages


def get_languages() -> list[str]:
    """Получить список доступных языков Tesseract."""
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
    os.environ["TESSDATA_PREFIX"] = TESSDATA_PREFIX
    try:
        return pytesseract.get_languages()
    except Exception:
        return ["rus"]
