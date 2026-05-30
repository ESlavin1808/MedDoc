"""
MedDoc NLP — извлечение медицинских сущностей и метаданных из текста.
- Контекстный анализ: диагнозы, лекарства, врачи
- Автозаполнение карточки: тип, дата, пациент, врач, клиника
- spaCy для NER + регулярные выражения для структурированных данных
"""

import logging
import threading
import re
import datetime

log = logging.getLogger(__name__)

_nlp = None
_nlp_lock = threading.Lock()

# ─── Медицинские термы ───────────────────────────────
MEDICAL_TERMS = {
    # Диагнозы
    "гипертония": "диагноз", "гипертонический": "диагноз",
    "диабет": "диагноз", "диабетический": "диагноз",
    "пневмония": "диагноз",
    "гастрит": "диагноз", "гастродуоденит": "диагноз",
    "анемия": "диагноз",
    "аритмия": "диагноз",
    "инфаркт": "диагноз", "инфаркт миокарда": "диагноз",
    "инсульт": "диагноз",
    "онкология": "диагноз", "опухоль": "диагноз", "новообразование": "диагноз",
    "артрит": "диагноз", "артроз": "диагноз",
    "астма": "диагноз",
    "бронхит": "диагноз",
    "цирроз": "диагноз",
    "гепатит": "диагноз",
    "пиелонефрит": "диагноз",
    "ишемия": "диагноз",
    "атеросклероз": "диагноз",
    "ожирение": "диагноз",
    "депрессия": "диагноз",
    "мигрень": "диагноз",
    "аллергия": "диагноз",
    "псориаз": "диагноз",
    "экзема": "диагноз",
    "мочекаменная": "диагноз",
    "желчекаменная": "диагноз",
    "панкреатит": "диагноз",
    "холецистит": "диагноз",
    "воспаление": "диагноз",
    "перелом": "диагноз",
    "грыжа": "диагноз",
    "киста": "диагноз",
    "полип": "диагноз",
    "варикоз": "диагноз",
    "тромбоз": "диагноз",
    "инфекция": "диагноз",
    "туберкулёз": "диагноз", "туберкулез": "диагноз",
    "менингит": "диагноз",
    "сепсис": "диагноз",
    "коллапс": "диагноз",
    "обморок": "диагноз",
    "стенокардия": "диагноз",
    "тахкардия": "диагноз", "тахикардия": "диагноз",
    # Лекарства
    "амитриптилин": "лекарство",
    "анальгин": "лекарство",
    "аспирин": "лекарство",
    "атенолол": "лекарство",
    "бисопролол": "лекарство",
    "глицин": "лекарство",
    "диклофенак": "лекарство",
    "дротаверин": "лекарство",
    "ибупрофен": "лекарство",
    "каптоприл": "лекарство",
    "кеторол": "лекарство",
    "корвалол": "лекарство",
    "метформин": "лекарство",
    "но-шпа": "лекарство",
    "омепразол": "лекарство",
    "парацетамол": "лекарство",
    "преднизолон": "лекарство",
    "цитрамон": "лекарство",
    "эналаприл": "лекарство",
    "лориатидин": "лекарство", "лоратидин": "лекарство",
    "цетрин": "лекарство",
    "супрастин": "лекарство",
    "амоксициллин": "лекарство",
    "азитромицин": "лекарство",
    "ципрофлоксацин": "лекарство",
    "доксициклин": "лекарство",
    "фурацилин": "лекарство",
    "активированный уголь": "лекарство",
    "витамин": "лекарство",
    "глюкоза": "лекарство",
    "физраствор": "лекарство", "натрия хлорид": "лекарство",
}

# ─── Фразы контекстного анализа ──────────────────────
CONFIRM_PHRASES = [
    "диагноз", "диагностирован", "установлен", "выявлен", "обнаружен",
    "страдает", "болен", "болеет", "заболевание",
    "жалобы на", "поступил с", "госпитализирован с",
    "назначено", "рекомендовано", "показано",
    "клинический диагноз", "основной диагноз", "сопутствующий диагноз",
    "заключение", "диагностировано",
]

NEGATE_PHRASES = [
    "проверка на", "анализ на", "обследование на", "скрининг на",
    "исключить", "исключение", "для исключения",
    "подозрение на", "подозревается",
    "дифференциальный диагноз", "диффдиагноз",
    "контроль", "мониторинг",
    "норма", "в норме", "не обнаружено", "отрицательно",
    "не выявлено", "не найдено", "без патологии",
    "профилактика", "профилактический",
    "направление на", "направлен на",
    "результат анализа", "результат обследования",
]

ABSENT_PHRASES = [
    "нет", "не", "без", "отсутствует", "отсутствие",
    "исключён", "исключена", "исключено",
]

# ─── Тип документа ───────────────────────────────────
DOC_TYPE_KEYWORDS = {
    "analysis": [
        "анализ крови", "общий анализ", "биохимический", "гемоглобин",
        "лейкоциты", "билирубин", "сахар", "холестерин", "глюкоза",
        "тромбоциты", "соэ", "анализ мочи", "копрограмма",
        "коагулограмма", "гормональный", "анализ кала",
    ],
    "examination": [
        "узи", "рентген", "мрт", "кт", "экг", "флюорография",
        "эндоскопия", "колоноскопия", "гастроскопия", "маммография",
        "томография", "сонография", "доплер", "спирография",
        "эхокг", "холтер", "электроэнцефалограмма",
    ],
    "diagnosis": [
        "диагноз", "заключение", "эпикриз", "выписка", "осмотр",
        "консультация", "протокол", "история болезни",
        "амбулаторная", "стационар", "госпитализация",
        "диспансерное", "профилактический осмотр",
        "клинический диагноз", "сопутствующий диагноз",
    ],
    "prescription": [
        "рецепт", "назначение", "назначено лечение",
        "рецептурный бланк", "выписан",
    ],
}

MONTHS_RU = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}


# ─── Загрузка spaCy ──────────────────────────────────
def get_nlp():
    """Ленивая загрузка spaCy-модели (singleton, thread-safe)."""
    global _nlp
    if _nlp is not None:
        return _nlp
    with _nlp_lock:
        if _nlp is not None:
            return _nlp
        try:
            import spacy
            log.info("Loading spaCy model 'ru_core_news_sm'...")
            _nlp = spacy.load("ru_core_news_sm")
            log.info("spaCy model loaded")
        except Exception as e:
            log.error("Failed to load spaCy model: %s", e)
            _nlp = None
    return _nlp


# ─── Контекстный анализ термина ──────────────────────
def _get_sentence(text_lower: str, term_pos: int) -> str:
    """Получить предложение, содержащее термин на позиции term_pos."""
    start = term_pos
    while start > 0:
        start -= 1
        if text_lower[start] in '.!?\n':
            start += 2
            break
    end = term_pos + 1
    while end < len(text_lower):
        if text_lower[end] in '.!?\n':
            end += 1
            break
        end += 1
    return text_lower[max(0, start):end]


def _check_context(text_lower: str, term: str) -> str:
    """
    Анализирует контекст вокруг термина на уровне предложения.
    Возвращает: confirmed / suspected / excluded / mentioned.
    """
    idx = text_lower.find(term)
    if idx < 0:
        return "mentioned"

    sentence = _get_sentence(text_lower, idx)
    start = max(0, idx - 30)
    end = min(len(text_lower), idx + len(term) + 30)
    window = text_lower[start:end]

    # Отрицание в предложении
    for phrase in ABSENT_PHRASES:
        if phrase in sentence:
            neg_idx = sentence.find(phrase)
            term_in_sent = sentence.find(term)
            if abs(neg_idx - term_in_sent) < 20:
                return "excluded"

    # Подтверждение в предложении
    for phrase in CONFIRM_PHRASES:
        if phrase in sentence:
            phrase_idx = sentence.find(phrase)
            term_in_sent = sentence.find(term)
            if abs(phrase_idx - term_in_sent) < 25:
                return "confirmed"

    # Подозрение/исключение в предложении
    for phrase in NEGATE_PHRASES:
        if phrase in sentence:
            phrase_idx = sentence.find(phrase)
            term_in_sent = sentence.find(term)
            if abs(phrase_idx - term_in_sent) < 25:
                return "suspected"

    # Запасная проверка в окне (для коротких текстов)
    for phrase in CONFIRM_PHRASES:
        if phrase in window:
            phrase_idx = window.find(phrase)
            term_in_w = window.find(term)
            if abs(phrase_idx - term_in_w) < 25:
                return "confirmed"
    for phrase in NEGATE_PHRASES:
        if phrase in window:
            phrase_idx = window.find(phrase)
            term_in_w = window.find(term)
            if abs(phrase_idx - term_in_w) < 25:
                return "suspected"

    return "mentioned"


# ─── Извлечение сущностей ────────────────────────────
def extract_entities(text: str) -> dict:
    """
    Извлечь сущности из текста с учётом контекста.
    Каждая сущность: {"text": "...", "context": "confirmed|suspected|excluded|mentioned"}
    """
    if not text or not text.strip():
        return {"diagnoses": [], "medications": [], "doctors": [], "dates": [], "other": []}

    nlp = get_nlp()
    if nlp is None:
        return {"error": "spaCy модель не загружена"}

    text_lower = text.lower()
    doc = nlp(text[:10000])

    result = {"diagnoses": [], "medications": [], "doctors": [], "dates": [], "other": []}
    seen = set()

    # Сущности от spaCy
    for ent in doc.ents:
        key = ent.text.strip()
        if not key or key.lower() in seen:
            continue
        seen.add(key.lower())
        if ent.label_ == "DATE":
            result["dates"].append({"text": key, "context": "mentioned"})
        elif ent.label_ in ("PERSON",):
            result["doctors"].append({"text": key, "context": "mentioned"})

    # Медицинские термы с контекстным анализом
    for term, category in MEDICAL_TERMS.items():
        if term in text_lower and term not in seen:
            seen.add(term)
            ctx = _check_context(text_lower, term)
            if ctx == "excluded":
                continue
            if category == "диагноз":
                result["diagnoses"].append({"text": term, "context": ctx})
            elif category == "лекарство":
                result["medications"].append({"text": term, "context": ctx})

    # Сортировка
    ctx_order = {"confirmed": 0, "suspected": 1, "mentioned": 2}
    for key in ("diagnoses", "medications"):
        result[key].sort(key=lambda x: ctx_order.get(x.get("context", "mentioned"), 3))
        result[key] = result[key][:10]

    return result


# ─── Сводка ──────────────────────────────────────────
def extract_summary(text: str) -> str:
    """Короткое резюме из сущностей (только confirmed/suspected)."""
    entities = extract_entities(text)
    if "error" in entities:
        return ""
    parts = []
    confirmed_diag = [e["text"] for e in entities["diagnoses"] if e.get("context") in ("confirmed", "suspected")]
    confirmed_meds = [e["text"] for e in entities["medications"] if e.get("context") in ("confirmed", "suspected")]
    mentioned_diag = [e["text"] for e in entities["diagnoses"] if e.get("context") == "mentioned"]
    if confirmed_diag:
        parts.append("📋 " + ", ".join(confirmed_diag[:5]))
    if confirmed_meds:
        parts.append("💊 " + ", ".join(confirmed_meds[:5]))
    if mentioned_diag and not confirmed_diag:
        parts.append("📎 " + ", ".join(mentioned_diag[:3]))
    if entities["doctors"]:
        doctors = [e["text"] for e in entities["doctors"]]
        parts.append("👨‍⚕️ " + ", ".join(doctors[:2]))
    return " · ".join(parts) if parts else ""


# ─── Парсинг даты ────────────────────────────────────
def _parse_date(raw: str) -> str | None:
    """Привести строку к YYYY-MM-DD."""
    raw = raw.strip()
    # дд.мм.гггг
    m = re.search(r'(\d{1,2})\s*[.\-/,]\s*(\d{1,2})\s*[.\-/,]\s*(\d{4})', raw)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= day <= 31 and 1 <= month <= 12 and 1900 <= year <= 2100:
            return f"{year:04d}-{month:02d}-{day:02d}"
    # число месяц год
    m = re.search(r'(\d{1,2})\s+([а-яё]+)\s+(\d{4})', raw.lower())
    if m:
        day, month_str, year = int(m.group(1)), m.group(2), int(m.group(3))
        month = MONTHS_RU.get(month_str)
        if month and 1 <= day <= 31 and 1900 <= year <= 2100:
            return f"{year:04d}-{month:02d}-{day:02d}"
    # гггг-мм-дд
    m = re.search(r'(\d{4})\s*[-/]\s*(\d{1,2})\s*[-/]\s*(\d{1,2})', raw)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= day <= 31 and 1 <= month <= 12 and 1900 <= year <= 2100:
            return f"{year:04d}-{month:02d}-{day:02d}"
    return None


# ─── Извлечение метаданных для карточки ──────────────

# ─── Нормализация ФИО ──────────────────────────
RE_FULL = re.compile(r'^([А-ЯЁ][а-яё]+)\s+([А-ЯЁ])[а-яё]*\s+([А-ЯЁ])[а-яё]*$')
RE_SHORT = re.compile(r'^([А-ЯЁ][а-яё]+)\s+([А-ЯЁ])\.[А-ЯЁ]\.$')
RE_SHORT_NODOT = re.compile(r'^([А-ЯЁ][а-яё]+)\s+([А-ЯЁ])\.[А-ЯЁ]$')
RE_FIRST = re.compile(r'^([А-ЯЁ][а-яё]+)\s+([А-ЯЁ])[а-яё]*$')

def normalize_name(name: str) -> str:
    """Привести ФИО к формату: Фамилия И.О."""
    name = name.strip().rstrip('.').strip()
    # Уже Фамилия И.О.
    if RE_SHORT.match(name):
        return name
    # Фамилия И.О (без последней точки)
    if RE_SHORT_NODOT.match(name):
        return name + '.'
    # Фамилия Имя Отчество (полное)
    m = RE_FULL.match(name)
    if m:
        return f'{m.group(1)} {m.group(2)}.{m.group(3)}.'
    # Фамилия Имя (без отчества)
    m = RE_FIRST.match(name)
    if m:
        return f'{m.group(1)} {m.group(2)}.'
    return name


def extract_metadata(text: str) -> dict:
    """
    Извлечь метаданные документа для автозаполнения карточки.
    Возвращает: {doc_type, doc_date, patient, doctor, clinic}
    """
    if not text or not text.strip():
        return {"doc_type": None, "doc_date": None, "patient": None, "doctor": None, "clinic": None}

    text_lower = text.lower()
    result = {"doc_type": None, "doc_date": None, "patient": None, "doctor": None, "clinic": None}

    # ─── 1. Тип документа ──────────────────────────────
    scores = {"analysis": 0, "examination": 0, "diagnosis": 0, "prescription": 0}
    for dtype, keywords in DOC_TYPE_KEYWORDS.items():
        for kw in keywords:
            if kw in text_lower:
                scores[dtype] += 1
    if any(scores.values()):
        result["doc_type"] = max(scores, key=scores.get)

    # ─── 2. Дата документа ─────────────────────────────
    date_patterns = [
        r'(?:дата|от)\s*[:.\-]?\s*(\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4})',
        # Дата на отдельной строке (с re.MULTILINE)
        r'^[^\S\n]*(\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4})\s*$',
        # Любая дата ДД.ММ.ГГГГ, НО не перед "рождения", не после "рождения"
        r'(?<!\d)(\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4})(?!\s*(?:г\.?р\.?\s*)?рожд|\s*\d{2}\.\d{2}\.[а-я])',
        r'(\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s+\d{4})',
        r'(\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2})',
    ]
    for pattern in date_patterns:
        # Первый паттерн (^...$) требует re.MULTILINE
        if pattern.startswith('^'):
            m = re.search(pattern, text, re.MULTILINE)
        else:
            m = re.search(pattern, text, re.IGNORECASE)
        if m:
            parsed = _parse_date(m.group(1))
            if parsed:
                result["doc_date"] = parsed
                break

    # ─── 3. Пациент ────────────────────────────────────
    pat_patterns = [
        # "ФИО ... дата рождения" — имя перед датой рождения (самый надёжный признак)
        r'([А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+)\s*[)\s]*(?:\d+\s+)?дата\s+рождения',
        # "ФИО ... возраст" — имя рядом с возрастом (тоже надёжно)
        r'([А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+)\s*[,\s]+(?:\d+\s*(?:лет|года|год))',
        # "Пациент: ...", "Больной: ..." и т.д.
        r'(?:пациент|пациентка|больной|больная|фио|фамилия)\s*[:.\-]?\s*([А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ](?:\.[а-яё]*|[а-яё]+)){1,3})',
    ]
    for pattern in pat_patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            result["patient"] = normalize_name(m.group(1))
            break

    # ─── 4. Врач ────────────────────────────────────────
    # Сначала "На приеме: ФИО" — это ВРАЧ, а не пациент!
    doc_pat = re.search(r'(?:на\s+при[её]ме|на\s+при[её]м[её])\s*[:.\-]?\s*([А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+)', text)
    if doc_pat:
        result["doctor"] = normalize_name(doc_pat.group(1))
    doc_pat2 = re.search(r'(?:на\s+при[её]ме|на\s+при[её]м[её])\s*[:.\-]?\s*([А-ЯЁ][а-яё]+\s+[А-ЯЁ]\.[А-ЯЁ]\.)', text)
    if not result["doctor"] and doc_pat2:
        result["doctor"] = doc_pat2.group(1).strip()

    # Затем через keyword + следующий паттерн имени
    if not result["doctor"]:
        doc_keywords = [r'\bврач\b', r'\bдоктор\b', r'лечащий\s+врач', r'\bзаведующий\b', r'\bпрофессор\b', r'\bдоцент\b']
        for kw in doc_keywords:
            for m_kw in re.finditer(kw, text, re.IGNORECASE):
                after = text[m_kw.end():m_kw.end()+60]
                # Ищем полное ФИО (Фамилия Имя Отчество — все с заглавной)
                m_name = re.match(r'\s*:\s*([А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+)', after)
                if m_name:
                    result["doctor"] = normalize_name(m_name.group(1))
                    break
                # Ищем Фамилия И.О.
                m_name = re.match(r'\s*:\s*([А-ЯЁ][а-яё]+\s+[А-ЯЁ]\.[А-ЯЁ]\.)', after)
                if m_name:
                    result["doctor"] = normalize_name(m_name.group(1))
                    break
            if result["doctor"]:
                break

    # Если врача не нашли явно — ищем ЛЮБОЕ другое полное ФИО
    if not result["doctor"]:
        all_names = re.findall(r'([А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+)', text)
        for name in all_names:
            if name != result.get("patient") and not any(kw in name for kw in ["Отделение", "Учреждение", "Институт", "Диагностики", "Здравоохранения"]):
                result["doctor"] = normalize_name(name)
                break

    # ─── 5. Клиника ────────────────────────────────────
    clinic_patterns = [
        # "ГОСУДАРСТВЕННОЕ ... УЧРЕЖДЕНИЕ ... БОЛЬНИЦА/ИНСТИТУТ/ЦЕНТР" (полное название)
        r'(?:ГОСУДАРСТВЕННОЕ|ФЕДЕРАЛЬНОЕ|МУНИЦИПАЛЬНОЕ|КРАЕВОЕ|ОБЛАСТНОЕ|РЕСПУБЛИКАНСКОЕ)[А-ЯЁ\s]{5,80}(?:УЧРЕЖДЕНИЕ|ПРЕДПРИЯТИЕ)[А-ЯЁ\s]{5,80}(?:БОЛЬНИЦА|ПОЛИКЛИНИКА|КЛИНИКА|ЦЕНТР|ИНСТИТУТ|ДИСПАНСЕР|ГОСПИТАЛЬ)[А-ЯЁ\s\-]{5,80}(?:\d{6}|\()',
        # МОНИКИ и подобные известные институты (сокращение в скобках)
        r'(?:ФГБУ|ГБУЗ|ГАУЗ|МБУЗ|ФГАУ|ФГБНУ)?[А-ЯЁ\s]{5,80}(?:КЛИНИЧЕСКИЙ|ОБЛАСТНОЙ|ГОРОДСКОЙ)?\s*(?:ИНСТИТУТ|БОЛЬНИЦА|ПОЛИКЛИНИКА|КЛИНИКА|ЦЕНТР|ДИСПАНСЕР|ГОСПИТАЛЬ)[А-ЯЁ\s\-\.\(\)]{3,30}\(?\s*(?:МОНИКИ|[А-ЯЁ]{2,10})\)?',
        r'(?:ГБУЗ|ГАУЗ|МБУЗ)?\s*(?:больница|поликлиника|клиника|центр)\s*(?:№\d+|им\.?\s*[А-ЯЁ][^,\n]{5,60})',
    ]
    for pattern in clinic_patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            result["clinic"] = m.group(0).strip()
            break

    # ─── 6. Запасной: spaCy NER ───────────────────────
    nlp = get_nlp()
    if nlp and (not result["patient"] or not result["doctor"] or not result["clinic"]):
        doc = nlp(text[:10000])

        if not result["patient"]:
            for ent in doc.ents:
                if ent.label_ == "PERSON":
                    name = ent.text.strip()
                    if len(name) >= 5:
                        ctx_start = max(0, ent.start_char - 40)
                        ctx_end = min(len(text), ent.end_char + 40)
                        ctx = text[ctx_start:ctx_end].lower()
                        if any(p in ctx for p in ["пациент", "больн", "фио", "фамилия", "имя", "поступил"]):
                            result["patient"] = name
                            break

        if not result["doctor"]:
            for ent in doc.ents:
                if ent.label_ == "PERSON":
                    name = ent.text.strip()
                    if not name or len(name) < 5:
                        continue
                    if result["patient"] and name == result["patient"]:
                        continue
                    ctx_start = max(0, ent.start_char - 40)
                    ctx_end = min(len(text), ent.end_char + 40)
                    ctx = text[ctx_start:ctx_end].lower()
                    if any(p in ctx for p in ["врач", "доктор", "лечащий", "зав.", "заведующий", "профессор", "доцент"]):
                        result["doctor"] = name
                        break

        if not result["clinic"]:
            clinic_terms = ["больница", "поликлиника", "клиника", "центр", "гбуз",
                            "диспансер", "госпиталь", "лаборатория", "институт",
                            "амбулатория", "станция", "отделение"]
            for ent in doc.ents:
                if ent.label_ == "ORG":
                    name = ent.text.strip()
                    if any(kw in name.lower() for kw in clinic_terms):
                        result["clinic"] = name
                        break

    return result


# ─── Тест ────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    print("=" * 60)
    print("ТЕСТ 1: Контекстный анализ диагнозов")
    print("=" * 60)
    tests_nlp = [
        ("1. ✅ Диагноз подтверждён",
         "Пациент: Иванов И.П.\nДиагноз: гипертония 2 степени.\nНазначено: каптоприл 25 мг."),
        ("2. 🔍 Исключение/проверка",
         "Пациент направлен на обследование для исключения гипертонии.\nПроверка на диабет."),
        ("3. 🔍 Подозрение",
         "Результаты анализа показывают подозрение на сахарный диабет."),
        ("4. ❌ Не обнаружено",
         "Гипертония не обнаружена. Диабет не выявлен."),
        ("5. ✅ Разные контексты в одном тексте",
         "Диагноз: гастрит. Также проведён анализ на анемию — не подтверждена."),
    ]
    for label, txt in tests_nlp:
        entities = extract_entities(txt)
        diagnoses = [f"{e['text']}({e['context']})" for e in entities.get("diagnoses", [])]
        meds = [f"{e['text']}({e['context']})" for e in entities.get("medications", [])]
        print(f"\n{label}")
        print(f"  Текст: {txt[:70]}...")
        print(f"  Диагнозы: {diagnoses}")
        print(f"  Лекарства: {meds}")

    print("\n" + "=" * 60)
    print("ТЕСТ 2: Извлечение метаданных")
    print("=" * 60)
    tests_meta = [
        ("Полная карточка",
         "ГБУЗ «Городская поликлиника №5»\n"
         "Пациент: Иванов Иван Петрович\n"
         "Дата: 15.03.2024\n"
         "Врач: Петрова А.С.\n"
         "Диагноз: гипертония 2 степени.\n"
         "Заключение: рекомендовано наблюдение."),
        ("Анализ крови",
         "ФИО: Сидорова Мария\n"
         "Дата: 12.05.2024\n"
         "Общий анализ крови\n"
         "Гемоглобин: 130 г/л\n"
         "Лейкоциты: 6.5\n"
         "Врач: Козлов Д.М."),
        ("ЭКГ",
         "ЭКГ № 123 от 20.01.2024\n"
         "Пациент: Петров П.П.\n"
         "Заключение: синусовый ритм."),
        ("Рецепт",
         "Рецепт\n"
         "Больной: Соколов А.И.\n"
         "Rp.: Амоксициллин 500 мг"),
        ("Только анализы без меток",
         "Результаты обследования:\n"
         "Глюкоза: 5.2 ммоль/л\n"
         "Холестерин: 4.8 ммоль/л"),
    ]
    for label, txt in tests_meta:
        print(f"\n{label}")
        print(f"  Текст: {txt[:60]}...")
        meta = extract_metadata(txt)
        for k, v in meta.items():
            print(f"  {k}: {v or '—'}")
