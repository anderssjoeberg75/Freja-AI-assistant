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
import hashlib
import logging
import secrets
import sqlite3
import time
from contextlib import contextmanager

from backend.config import DB_FILE, DATABASE_URL
from backend.crypto_utils import encrypt_value, decrypt_value
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

logger = logging.getLogger("freja.database")

# In-memory TTL cache for decrypted API keys: (db_file_str, key_name, user_id) -> (expires_at, value)
_API_KEY_CACHE: dict[tuple[str, str, int], tuple[float, str | None]] = {}
_API_KEY_CACHE_TTL = 30.0


def clear_api_key_cache():
    """Clears the in-memory decrypted API key cache."""
    _API_KEY_CACHE.clear()

def _with_pg_driver(url: str) -> str:
    """Pins the psycopg2 driver that requirements.txt installs. SQLAlchemy 2.1 maps a bare
    postgresql:// URL to psycopg (v3), which isn't installed, so Postgres mode always fell
    back to SQLite."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix):]
    return url


def _is_postgres_url(url: str) -> bool:
    return url.startswith(("postgresql://", "postgres://", "postgresql+"))


active_db_url = _with_pg_driver(DATABASE_URL)
if _is_postgres_url(active_db_url):
    try:
        temp_engine = create_engine(active_db_url, pool_pre_ping=True)
        with temp_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine = temp_engine
    except Exception as _db_err:
        logger.warning("[FREJA DB WARNING] Could not connect to PostgreSQL (%s). Falling back to SQLite.", _db_err)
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
    if _is_postgres_url(DATABASE_URL):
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

    # Through the SQLAlchemy engine, so Postgres mode reads the same store init_db() seeds
    # (#31). The user's own row wins over a shared NULL row (CASE, not `ORDER BY (a = b)`,
    # because Postgres sorts the NULL comparison first).
    query = text(
        "SELECT key_value FROM api_keys WHERE key_name = :k AND (user_id = :u OR user_id IS NULL) "
        "ORDER BY CASE WHEN user_id = :u THEN 0 ELSE 1 END LIMIT 1"
    )
    with engine.connect() as conn:
        row = conn.execute(query, {"k": key_name, "u": user_id}).fetchone()
        if not row or row[0] is None:
            alt_key = KEY_ALIASES.get(key_name) or REVERSE_KEY_ALIASES.get(key_name)
            if alt_key:
                row = conn.execute(query, {"k": alt_key, "u": user_id}).fetchone()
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

    with engine.begin() as conn:
        for k in keys_to_set:
            params = {"k": k, "u": user_id, "v": encrypted}
            exists = conn.execute(
                text("SELECT 1 FROM api_keys WHERE key_name = :k AND (user_id = :u OR user_id IS NULL)"), params
            ).fetchone()
            if exists:
                conn.execute(
                    text("UPDATE api_keys SET key_value = :v, user_id = :u WHERE key_name = :k AND (user_id = :u OR user_id IS NULL)"),
                    params,
                )
            else:
                conn.execute(text("INSERT INTO api_keys (user_id, key_name, key_value) VALUES (:u, :k, :v)"), params)
    _API_KEY_CACHE.clear()


def find_api_keys_by_prefix(prefix: str, owner_only: bool = False) -> list:
    """(key_name, decrypted value) for every stored key whose name starts with prefix.

    owner_only limits the search to the administrator's (user 1) and shared rows, so another
    account cannot plant entries in owner-facing lists (#59)."""
    sql = "SELECT key_name, key_value FROM api_keys WHERE key_name LIKE :p"
    if owner_only:
        sql += " AND (user_id = 1 OR user_id IS NULL)"
    with engine.connect() as conn:
        rows = conn.execute(text(sql), {"p": prefix + "%"}).fetchall()
    return [(name, decrypt_value(value).strip() if value else "") for name, value in rows]


def delete_api_keys(key_names: list) -> int:
    """Deletes the named keys (all owners); returns how many rows were removed."""
    if not key_names:
        return 0
    with engine.begin() as conn:
        deleted = 0
        for name in key_names:
            deleted += conn.execute(text("DELETE FROM api_keys WHERE key_name = :k"), {"k": name}).rowcount
    _API_KEY_CACHE.clear()
    return deleted


def append_chat_message(user_id: int, sender: str, content: str, channel: str) -> None:
    """Appends one chat_history row through the engine, so the Telegram and converse paths
    write to the same database the ORM chat routes read (#31)."""
    import datetime as _dt
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO chat_history (user_id, sender, content, timestamp, channel) VALUES (:u, :s, :c, :t, :ch)"),
            {"u": user_id, "s": sender, "c": content, "t": _dt.datetime.now().isoformat(), "ch": channel},
        )


def recent_chat_messages(user_id: int, limit: int) -> list:
    """user_id's newest chat_history rows as (sender, content), newest first. The admin
    (user 1) also owns legacy rows stored without a user_id."""
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT sender, content FROM chat_history WHERE user_id = :u OR (user_id IS NULL AND :u = 1) "
                 "ORDER BY id DESC LIMIT :n"),
            {"u": user_id, "n": limit},
        ).fetchall()


def get_all_api_keys(unmask: bool = False, user_id: int = 1) -> dict:
    """Returns every stored key, keyed by key_name for user_id (used by the settings endpoint).

    Sensitive values (API keys, client secrets, passwords, refresh tokens, web-login
    credentials, the database URL) are always masked. `unmask=True` only reveals Freja's own
    access token, which the HUD needs to pair other devices; third-party secrets never leave
    the server (#59, #102).
    """
    sensitive_keywords = {
        "secret", "token", "password", "pass", "apikey", "api_key", "email", "credential",
        "cookie", "private", "database_url", "_dsn",
    }
    sensitive_prefixes = ("login_",)
    unmaskable = {"freja_access_token"}
    non_sensitive_keys = {
        "last_sync_google_calendar"
    }

    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT key_name, key_value FROM api_keys WHERE user_id = :u OR user_id IS NULL "
                 "ORDER BY CASE WHEN user_id = :u THEN 0 ELSE 1 END"),
            {"u": user_id},
        ).fetchall()
    
    result = {}
    for name, value in rows:
        decrypted = decrypt_value(value).strip() if value else ""
        
        name_lower = name.lower()
        is_sensitive = (
            (any(kw in name_lower for kw in sensitive_keywords) or name_lower.startswith(sensitive_prefixes))
            and name not in non_sensitive_keys
        )

        if decrypted and is_sensitive and not (unmask and name in unmaskable):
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
                        logger.info("[FREJA] Added missing column %s.user_id.", table_name)
    except Exception as err:
        logger.warning("[FREJA DB WARNING] Column check skipped/failed: %s", err)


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
    # backend/config.py reads the secret from the SQLite file before any engine exists, so the
    # secret always lives there - also in Postgres mode, where the file is only a bootstrap store.
    with get_db_connection() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS api_keys (user_id BIGINT NOT NULL, key_name VARCHAR NOT NULL, "
            "key_value VARCHAR, PRIMARY KEY (user_id, key_name))"
        )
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
        # The last two were hard-coded in client/app.js + ui-init.js and are in git history.
        # Stored as SHA-256 hashes so the retired values are not repeated in the source.
        LEGACY_WEAK_TOKEN_SHA256 = {
            hashlib.sha256(b'freja_secret').hexdigest(),
            hashlib.sha256(b'freja1234').hexdigest(),
            'b953e9de8345b8acb6d68931f7c7204120cd1a4091f5e43d66f62be469ce09d0',
            '465bb5a4e094dec6cd3ef7e56d9589b66e669671882747d6eba1eed2f3de1bef',
        }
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
            logger.info("[FREJA] Generated a new secure access token.")
        else:
            decrypted_token = decrypt_value(row[0]).strip()
            if not decrypted_token:
                # Stored but undecryptable (keys.db moved without .freja_secret.key, or
                # FREJA_ENCRYPTION_KEY changed): every X-Freja-Token client would get 401
                # forever, so issue a new token and say so loudly (#60).
                new_token = secrets.token_urlsafe(32)
                db.execute(
                    text("UPDATE api_keys SET key_value = :val WHERE key_name = 'freja_access_token' AND (user_id = 1 OR user_id IS NULL)"),
                    {"val": encrypt_value(new_token)}
                )
                db.commit()
                logging.getLogger("freja").critical(
                    "[FREJA] The stored access token could not be decrypted (encryption key "
                    "mismatch). A new access token was generated - see Settings."
                )
            elif (hashlib.sha256(decrypted_token.encode()).hexdigest() in LEGACY_WEAK_TOKEN_SHA256
                  or hashlib.sha256(str(row[0]).encode()).hexdigest() in LEGACY_WEAK_TOKEN_SHA256):
                new_token = secrets.token_urlsafe(32)
                db.execute(
                    text("UPDATE api_keys SET key_value = :val WHERE key_name = 'freja_access_token'"),
                    {"val": encrypt_value(new_token)}
                )
                db.commit()
                logger.info("[FREJA] Rotated a weak default token to a new random access token.")

    _persist_bootstrap_jwt_secret()

    # Tools enabled by default when unset. Outbound/agentic and camera/screen tools
    # (run_web_agent, capture_screen, take_selfie, antigravity_coding_help) are NOT: together
    # they let a prompt injection read data and send it out with no prompt (#121, #151). They
    # ask once per call until the user chooses "Allow always". Existing settings are kept.
    for default_tool_key in (
        "freja_tool_manage_projects_allowed",
        "freja_tool_send_video_message_allowed",
        "freja_tool_roburformaai_query_allowed",
        "freja_tool_roburformaai_log_workout_allowed",
        "freja_tool_roburformaai_log_body_metrics_allowed",
        "freja_tool_pfsense_query_allowed",
        "freja_tool_unifi_query_allowed",
    ):
        if get_api_key(default_tool_key) is None:
            set_api_key(default_tool_key, "true")
    if get_api_key("freja_omniroute_base_url") is None:
        set_api_key("freja_omniroute_base_url", "http://192.168.107.15:20128/v1")
    if get_api_key("freja_roburformaai_mcp_url") is None:
        set_api_key("freja_roburformaai_mcp_url", "https://mcp.roburformaai.app/mcp")
    _warn_if_leaked_omniroute_key()
    _purge_removed_instagram_keys()
    _purge_removed_voice_keys()
    _migrate_legacy_tool_permissions_121()
    _migrate_deprecated_gemini_model()


def _migrate_deprecated_gemini_model() -> None:
    """Replace retired gemini-2.5-flash default with gemini-3.5-flash-lite."""
    if get_api_key("freja_gemini_model") == "gemini-2.5-flash":
        set_api_key("freja_gemini_model", "gemini-3.5-flash-lite")
        logging.getLogger("freja").info(
            "[FREJA DB] Migrated deprecated freja_gemini_model 'gemini-2.5-flash' -> 'gemini-3.5-flash-lite'."
        )


def _migrate_legacy_tool_permissions_121() -> None:
    """One-time migration (#161): reset four sensitive tools that #121 removed from the
    default-allowed list so existing installs don't keep them 'allowed' without prompting."""
    if get_api_key("freja_migration_121_done") is not None:
        return
    reset = []
    for key in (
        "freja_tool_run_web_agent_allowed",
        "freja_tool_capture_screen_allowed",
        "freja_tool_take_selfie_allowed",
        "freja_tool_antigravity_coding_help_allowed",
    ):
        if get_api_key(key) == "true":
            set_api_key(key, "false")
            reset.append(key)
    set_api_key("freja_migration_121_done", "true")
    if reset:
        logging.getLogger("freja").info(
            "[FREJA DB] Security migration (#121/#161): reset %s to 'false' (Ask). "
            "You can re-enable 'Allow always' in Settings.",
            ", ".join(reset),
        )


def _purge_removed_instagram_keys() -> None:
    """Instagram support was removed: delete its stored tokens and settings so no Meta
    access token lingers in keys.db."""
    try:
        with engine.begin() as conn:
            removed = conn.execute(text(
                "DELETE FROM api_keys WHERE key_name LIKE 'freja_instagram_%' "
                "OR key_name LIKE 'freja_tool_%instagram%'"
            )).rowcount
        if removed:
            _API_KEY_CACHE.clear()
            logger.info("[FREJA DB] Removed %d stored Instagram setting(s); Instagram support was removed.", removed)
    except Exception as exc:
        logger.warning("[FREJA DB] Could not purge stored Instagram settings: %s", exc)


def _purge_removed_voice_keys() -> None:
    """VoiceStudio and ElevenLabs voice support were removed: delete stored keys and URLs
    so third-party voice credentials do not linger in keys.db."""
    try:
        with engine.begin() as conn:
            removed = conn.execute(text(
                "DELETE FROM api_keys WHERE key_name IN ("
                "'freja_eleven_apikey', 'elevenlabs_api_key', "
                "'voicestudio_api_key', 'voicestudio_base_url')"
            )).rowcount
        if removed:
            _API_KEY_CACHE.clear()
            logger.info("[FREJA DB] Removed %d stored VoiceStudio/ElevenLabs setting(s).", removed)
    except Exception as exc:
        logger.warning("[FREJA DB] Could not purge stored VoiceStudio/ElevenLabs settings: %s", exc)
