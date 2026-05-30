"""
Криптография MedDoc — AES-256-GCM шифрование файлов,
PBKDF2-HMAC-SHA256 для вывода ключа из пароля.
"""

import os
import json
import hashlib
import base64
import logging
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger(__name__)

# Константы
SALT_SIZE = 32
KEY_SIZE = 32       # AES-256
NONCE_SIZE = 12     # GCM standard
PBKDF2_ITERATIONS = 600_000

DATA_DIR = None  # устанавливается при запуске


def set_data_dir(path: str):
    global DATA_DIR
    DATA_DIR = path


# ─── Работа с паролем ───────────────────────────────────

def _hash_path() -> str:
    """Путь к файлу хеша пароля."""
    return os.path.join(DATA_DIR, ".password.hash")


def hash_password(password: str) -> str:
    """Создать хеш пароля (SHA-256 + соль)."""
    salt = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return base64.b64encode(salt + h).decode("utf-8")


def verify_password(password: str, stored: str) -> bool:
    """Проверить пароль против сохранённого хеша."""
    raw = base64.b64decode(stored.encode("utf-8"))
    salt, h = raw[:16], raw[16:]
    check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return h == check


def password_exists() -> bool:
    """Проверить, задан ли пароль (первый запуск или нет)."""
    return os.path.exists(_hash_path())


def save_password_hash(pw_hash: str):
    """Сохранить хеш пароля."""
    with open(_hash_path(), "w", encoding="utf-8") as f:
        f.write(pw_hash)


def load_password_hash() -> str:
    """Загрузить хеш пароля."""
    with open(_hash_path(), "r", encoding="utf-8") as f:
        return f.read().strip()


# ─── Вывод ключа шифрования ────────────────────────────

def _key_path() -> str:
    return os.path.join(DATA_DIR, ".data.key")


def derive_key(password: str) -> bytes:
    """Вывести ключ шифрования из пароля (PBKDF2 + соль)."""
    salt_path = os.path.join(DATA_DIR, ".key.salt")
    if not os.path.exists(salt_path):
        salt = os.urandom(SALT_SIZE)
        with open(salt_path, "wb") as f:
            f.write(salt)
    else:
        with open(salt_path, "rb") as f:
            salt = f.read()

    key = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
        dklen=KEY_SIZE,
    )
    return key


# ─── Шифрование файлов ─────────────────────────────────

def encrypt_file(data: bytes, key: bytes) -> bytes:
    """Зашифровать данные AES-256-GCM."""
    aesgcm = AESGCM(key)
    nonce = os.urandom(NONCE_SIZE)
    ct = aesgcm.encrypt(nonce, data, None)
    return nonce + ct


def decrypt_file(data: bytes, key: bytes) -> bytes:
    """Расшифровать данные AES-256-GCM."""
    aesgcm = AESGCM(key)
    nonce, ct = data[:NONCE_SIZE], data[NONCE_SIZE:]
    return aesgcm.decrypt(nonce, ct, None)


# ─── Recovery code ─────────────────────────────────────

def generate_recovery_code() -> str:
    """Сгенерировать код восстановления (12 слов)."""
    import random
    words = [
        "альфа", "белый", "вектор", "город", "домен", "ежевика",
        "заря", "импульс", "квант", "луч", "метод", "нейрон",
        "образ", "поток", "режим", "система", "темп", "узел",
        "файл", "хаос", "центр", "часть", "шифр", "эфир",
        "юнион", "якорь", "берег", "волна", "градиент", "дрейф",
    ]
    return " ".join(random.sample(words, 12))


def save_recovery_code(code: str):
    """Сохранить код восстановления в файл."""
    path = os.path.join(DATA_DIR, ".recovery.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)


def load_recovery_code() -> str:
    """Загрузить код восстановления."""
    path = os.path.join(DATA_DIR, ".recovery.txt")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    return ""
