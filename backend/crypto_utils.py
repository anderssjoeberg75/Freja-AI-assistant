"""Encryption helpers for secrets persisted in Freja's SQLite database."""

import logging
import os
import stat

from cryptography.fernet import Fernet, InvalidToken

from backend.config import PROJECT_ROOT

logger = logging.getLogger("freja.crypto")

ENC_PREFIX = "enc:"
_KEY_FILE = PROJECT_ROOT / ".freja_secret.key"

_fernet = None
_decrypt_failures = 0


def _load_or_create_key() -> bytes:
    env_key = os.environ.get("FREJA_ENCRYPTION_KEY")
    if env_key:
        return env_key.encode("utf-8")

    if _KEY_FILE.exists():
        return _KEY_FILE.read_bytes().strip()

    key = Fernet.generate_key()
    try:
        # Create the file with 0600 atomically (O_EXCL + mode) instead of writing it with the
        # default umask and chmod-ing afterwards, which left a window where another local user
        # could read the master key (#62). On Windows the mode only controls read-only.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(_KEY_FILE, flags, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(fd, "wb") as fh:
            fh.write(key)
    except FileExistsError:
        # Another process created it first - use that key so both agree.
        return _KEY_FILE.read_bytes().strip()
    except OSError as err:
        logger.error("Could not persist the encryption key to %s: %s", _KEY_FILE, err)
    return key


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(_load_or_create_key())
    return _fernet


def encrypt_value(value):
    """Encrypts a secret for storage. None/empty values pass through unchanged."""
    if value is None or value == "":
        return value
    val_str = str(value)
    token = _get_fernet().encrypt(val_str.encode("utf-8")).decode("utf-8")
    return ENC_PREFIX + token


def decrypt_value(value):
    """Decrypts a stored secret. Values without the enc: prefix are legacy
    plaintext (written before encryption-at-rest existed) and are returned
    unchanged, so existing installs keep working with no migration step."""
    if not value or not isinstance(value, str) or not value.startswith(ENC_PREFIX):
        return str(value) if value is not None else ""
    token = value[len(ENC_PREFIX):]
    try:
        return _get_fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        global _decrypt_failures
        _decrypt_failures += 1
        logger.error(
            "Failed to decrypt a stored secret: the encryption key does not match the one the "
            "database was written with (was keys.db moved without .freja_secret.key, or did "
            "FREJA_ENCRYPTION_KEY change?). The affected secret is treated as unset (#60)."
        )
        return ""


def decrypt_failure_count() -> int:
    """How many secrets failed to decrypt since start-up (key mismatch indicator)."""
    return _decrypt_failures
