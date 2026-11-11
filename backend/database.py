"""Database schema initialization and migrations.

Everything lives in one SQLite file (`keys.db`). Two things are worth knowing before
debugging anything here:

  * WAL journal mode is enabled per connection, so concurrent readers never block the
    single writer. That is what lets a background sync task write while an HTTP request reads.
  * Values in `api_keys` are encrypted at rest (see `backend/crypto_utils.py`). Reading a row
    directly with the `sqlite3` CLI therefore shows ciphertext, not the key - use
    `get_api_key()` instead.
"""

import datetime
import secrets
import sqlite3
import time
from contextlib import contextmanager

from backend.config import DB_FILE, DATABASE_URL
from backend.crypto_utils import encrypt_value, decrypt_value
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# In-memory TTL cache for decrypted API keys: (db_file_str, key_name, user_id) -> (expires_at, value)
_API_KEY_CACHE: dict[tuple[str, str, int], tuple[float, str | None]] = {}
_API_KEY_CACHE_TTL = 30.0


def clear_api_key_cache():
    """Clears the in-memory decrypted API key cache."""
    _API_KEY_CACHE.clear()

active_db_url = DATABASE_URL
if active_db_url.startswith("postgresql://") or active_db_url.startswith("postgres://"):
    try:
        temp_engine = create_engine(active_db_url, pool_pre_ping=True)
        with temp_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine = temp_engine
    except Exception as _db_err:
        import sys
        print(f"[FREJA DB WARNING] Could not connect to PostgreSQL ({_db_err}). Falling back to SQLite.", file=sys.stderr)
        active_db_url = f"sqlite:///{DB_FILE}"
        engine = create_engine(active_db_url, connect_args={"timeout": 30}, pool_pre_ping=True)
else:
    engine = create_engine(active_db_url, connect_args={"timeout": 30}, pool_pre_ping=True)

DATABASE_URL = active_db_url
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

@contextmanager
def get_db_session():
    """Context manager for SQLAlchemy database sessions."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def get_db_connection():
    """Context manager for SQLite database connections with WAL and performance pragmas enabled."""
    conn = sqlite3.connect(DB_FILE, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=-16000")
    try:
        yield conn
    finally:
        if conn.total_changes > 0:
            _API_KEY_CACHE.clear()
        conn.close()



def get_db_info():
    """Returns database engine type and status label."""
    if DATABASE_URL.startswith("postgresql://") or DATABASE_URL.startswith("postgres://"):
        return {
            "type": "postgresql",
            "label": "PostgreSQL",
            "is_sqlite": False
        }
    return {
        "type": "sqlite",
        "label": "WAL Mode (SQLite)",
        "is_sqlite": True
    }


# Legacy setting names kept working after the `freja_`-prefixed rename. `get_api_key()`
# falls back through this map in both directions, so an old database and a new one both
# resolve the same value without a migration.
KEY_ALIASES = {
    'telegram_bot_token': 'freja_telegram_bot_token',
    'telegram_chat_id': 'freja_telegram_chat_id',
    'gemini_api_key': 'freja_gemini_apikey',
    'elevenlabs_api_key': 'freja_eleven_apikey',
    'mem0_api_key': 'freja_mem0_apikey',
    'google_calendar_client_id': 'freja_google_calendar_client_id',
    'google_calendar_client_secret': 'freja_google_calendar_client_secret',
    'google_calendar_refresh_token': 'freja_google_calendar_refresh_token',
    'claude_api_key': 'freja_claude_apikey',
    'ollama_base_url': 'freja_ollama_base_url',
    'ollama_model': 'freja_ollama_model',
}

REVERSE_KEY_ALIASES = {v: k for k, v in KEY_ALIASES.items()}

def get_api_key(key_name: str, user_id: int = 1):
    """Fetches and decrypts a single value from the api_keys table for user_id.
    Uses an in-memory TTL cache to avoid repeated SQLite opens and Fernet decryptions on hot paths.
    """
    cache_key = (str(DB_FILE), key_name, user_id)
    now = time.monotonic()
    cached = _API_KEY_CACHE.get(cache_key)
    if cached is not None and now < cached[0]:
        return cached[1]

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT key_value FROM api_keys WHERE key_name = ? AND (user_id = ? OR user_id IS NULL) ORDER BY (user_id = ?) DESC LIMIT 1",
            (key_name, user_id, user_id)
        )
        row = cursor.fetchone()
        if not row or row[0] is None:
            alt_key = KEY_ALIASES.get(key_name) or REVERSE_KEY_ALIASES.get(key_name)
            if alt_key:
                cursor.execute(
                    "SELECT key_value FROM api_keys WHERE key_name = ? AND (user_id = ? OR user_id IS NULL) ORDER BY (user_id = ?) DESC LIMIT 1",
                    (alt_key, user_id, user_id)
                )
                row = cursor.fetchone()
    if not row or row[0] is None:
        _API_KEY_CACHE[cache_key] = (now + _API_KEY_CACHE_TTL, None)
        return None
    val = decrypt_value(row[0]).strip()
    _API_KEY_CACHE[cache_key] = (now + _API_KEY_CACHE_TTL, val)
    return val


def set_api_key(key_name: str, value: str, user_id: int = 1):
    """Encrypts and upserts a value into api_keys table. Also saves alias key for backward compatibility."""
    _API_KEY_CACHE.clear()
    encrypted = encrypt_value(value)
    keys_to_set = [key_name]
    alt_key = KEY_ALIASES.get(key_name) or REVERSE_KEY_ALIASES.get(key_name)
    if alt_key:
        keys_to_set.append(alt_key)

    with get_db_connection() as conn:
        cursor = conn.cursor()
        for k in keys_to_set:
            cursor.execute(
                "SELECT 1 FROM api_keys WHERE key_name = ? AND (user_id = ? OR user_id IS NULL)",
                (k, user_id),
            )
            if cursor.fetchone():
                cursor.execute(
                    "UPDATE api_keys SET key_value = ?, user_id = ? WHERE key_name = ? AND (user_id = ? OR user_id IS NULL)",
                    (encrypted, user_id, k, user_id),
                )
            else:
                cursor.execute(
                    "INSERT INTO api_keys (user_id, key_name, key_value) VALUES (?, ?, ?)",
                    (user_id, k, encrypted),
                )
        conn.commit()


def get_all_api_keys(unmask: bool = False, user_id: int = 1) -> dict:
    """Returns every stored key, keyed by key_name for user_id (used by the settings endpoint).
    Sensitive values (API keys, client secrets, passwords, and tokens) are masked automatically
    unless unmask is set to True.
    """
    sensitive_keywords = {"secret", "token", "password", "apikey", "api_key", "email"}
    non_sensitive_keys = {
        "freja_instagram_business_account_id",
        "freja_instagram_username",
        "last_sync_google_calendar"
    }

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT key_name, key_value FROM api_keys WHERE user_id = ? OR user_id IS NULL ORDER BY (user_id = ?) DESC",
            (user_id, user_id)
        )
        rows = cursor.fetchall()
    
    result = {}
    for name, value in rows:
        decrypted = decrypt_value(value).strip() if value else ""
        
        name_lower = name.lower()
        is_sensitive = (
            any(kw in name_lower for kw in sensitive_keywords)
            and name not in non_sensitive_keys
        )
        
        if decrypted and is_sensitive and not unmask:
            result[name] = "••••••••"
        else:
            result[name] = decrypted
    return result


def _ensure_columns():
    """Adds any missing columns (e.g. user_id) to existing database tables idempotently."""
    from sqlalchemy import inspect
    try:
        inspector = inspect(engine)
        tables_to_check = [
            'google_calendar_events',
            'chat_history', 'api_keys'
        ]
        with engine.begin() as conn:
            for table_name in tables_to_check:
                if inspector.has_table(table_name):
                    existing_cols = {c['name'] for c in inspector.get_columns(table_name)}
                    if 'user_id' not in existing_cols:
                        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN user_id BIGINT DEFAULT 1"))
                        print(f"[FREJA] Added missing column {table_name}.user_id.")
    except Exception as err:
        print(f"[FREJA DB WARNING] Column check skipped/failed: {err}")


# SHA-256 of the OmniRoute API key that used to be hard-coded and seeded into every install
# (#22). The key itself is public via git history; only its hash is kept, to warn operators
# who still have it stored.
_LEAKED_OMNIROUTE_KEY_SHA256 = "95505b601c1c3d020e3d7a6f38234a5fb73e104ee114957b65fd949bf8c3e508"


def _warn_if_leaked_omniroute_key():
    import hashlib
    import logging
    stored = get_api_key("freja_omniroute_api_key") or ""
    if stored and hashlib.sha256(stored.encode()).hexdigest() == _LEAKED_OMNIROUTE_KEY_SHA256:
        logging.getLogger("freja").critical(
            "[FREJA] freja_omniroute_api_key is the key that was committed to git and is public. "
            "Rotate it on the OmniRoute server and save the new key in Settings."
        )


def _persist_bootstrap_jwt_secret():
    """Stores the JWT secret that backend.config generated before the schema existed (#35).

    On a fresh install config.py runs before init_db(), finds no api_keys table and falls back
    to a random secret. Persisting exactly that value keeps every JWT issued in this process
    valid after a restart. If an admin row already exists it wins and nothing is written.
    """
    from backend import config
    if not config.JWT_SECRET_NEEDS_PERSIST:
        return
    import logging
    log = logging.getLogger("freja")
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT key_value FROM api_keys WHERE key_name = 'freja_jwt_secret' AND user_id = 1"
        ).fetchone()
        if row and row[0]:
            stored = decrypt_value(row[0]).strip()
            if stored and stored != config.JWT_SECRET:
                log.critical("[FREJA] A JWT secret appeared in the database after startup; "
                             "restart Freja so it is used for signing.")
            config.JWT_SECRET_NEEDS_PERSIST = False
            return
        conn.execute(
            "INSERT INTO api_keys (user_id, key_name, key_value) VALUES (1, 'freja_jwt_secret', ?)",
            (encrypt_value(config.JWT_SECRET),),
        )
        conn.commit()
    config.JWT_SECRET_NEEDS_PERSIST = False
    log.info("[FREJA] Persisted the bootstrap JWT secret generated on first start.")


def init_db():
    """Initializes the database schema and creates tables if they don't exist."""
    from backend.models import Base
    Base.metadata.create_all(bind=engine)
    _ensure_columns()

    with get_db_session() as db:
        # Seed a strong random access token on first start, and rotate away from known weak/legacy defaults.
        LEGACY_WEAK_TOKENS = ('freja_secret', 'freja1234')
        row = db.execute(text("SELECT key_value FROM api_keys WHERE key_name = 'freja_access_token' AND (user_id = 1 OR user_id IS NULL)")).fetchone()
        if row is None or not row[0]:
            new_token = secrets.token_urlsafe(32)
            try:
                db.execute(
                    text("INSERT INTO api_keys (user_id, key_name, key_value) VALUES (1, 'freja_access_token', :val)"),
                    {"val": encrypt_value(new_token)}
                )
                db.commit()
            except Exception:
                db.rollback()
                db.execute(
                    text("UPDATE api_keys SET key_value = :val WHERE key_name = 'freja_access_token' AND (user_id = 1 OR user_id IS NULL)"),
                    {"val": encrypt_value(new_token)}
                )
                db.commit()
            print("[FREJA] Generated a new secure access token.")
        else:
            decrypted_token = decrypt_value(row[0]).strip()
            if decrypted_token in LEGACY_WEAK_TOKENS or row[0] in LEGACY_WEAK_TOKENS:
                new_token = secrets.token_urlsafe(32)
                db.execute(
                    text("UPDATE api_keys SET key_value = :val WHERE key_name = 'freja_access_token'"),
                    {"val": encrypt_value(new_token)}
                )
                db.commit()
                print("[FREJA] Rotated a weak default token to a new random access token.")

    _persist_bootstrap_jwt_secret()

    # Default Antigravity + OmniRoute coding assistance and workspace/browser/optics tools to enabled if unset.
    for default_tool_key in (
        "freja_tool_antigravity_coding_help_allowed",
        "freja_tool_run_web_agent_allowed",
        "freja_tool_manage_projects_allowed",
        "freja_tool_capture_screen_allowed",
    ):
        if get_api_key(default_tool_key) is None:
            set_api_key(default_tool_key, "true")
    if get_api_key("freja_omniroute_base_url") is None:
        set_api_key("freja_omniroute_base_url", "http://192.168.107.15:20128/v1")
    _warn_if_leaked_omniroute_key()
