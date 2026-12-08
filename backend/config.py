"""Runtime configuration for the Freja backend."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("FREJA_PORT", "8888"))
DB_FILE = os.environ.get("FREJA_DB_FILE", str(PROJECT_ROOT / "keys.db"))

def _get_database_url():
    if "DATABASE_URL" in os.environ:
        return os.environ["DATABASE_URL"]
    if os.path.exists(DB_FILE):
        try:
            import sqlite3
            from backend.crypto_utils import decrypt_value
            conn = sqlite3.connect(DB_FILE)
            cur = conn.cursor()
            cur.execute("SELECT key_value FROM api_keys WHERE key_name = 'freja_database_url' AND user_id = 1")
            row = cur.fetchone()
            conn.close()
            if row and row[0]:
                val = decrypt_value(row[0]).strip()
                if val:
                    return val
        except Exception:
            pass
    return f"sqlite:///{DB_FILE}"

# True when JWT_SECRET below had to be generated before the api_keys table existed (fresh
# install: this module is imported before init_db() creates the schema). init_db() then
# persists that same secret, so tokens issued during the first run survive a restart (#35).
JWT_SECRET_NEEDS_PERSIST = False


def _get_jwt_secret() -> str:
    global JWT_SECRET_NEEDS_PERSIST
    env_secret = os.environ.get("JWT_SECRET")
    if env_secret:
        return env_secret
    try:
        import sqlite3, secrets
        from backend.crypto_utils import decrypt_value, encrypt_value
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        cur.execute("SELECT key_value FROM api_keys WHERE key_name = 'freja_jwt_secret' AND user_id = 1")
        row = cur.fetchone()
        if row and row[0]:
            val = decrypt_value(row[0]).strip()
            if val:
                conn.close()
                return val
            # The row exists but cannot be decrypted (encryption key changed or missing).
            # Replace it instead of failing on a duplicate INSERT and falling back to a new
            # random secret on every start, which silently invalidated all JWTs (#60).
            import logging
            logging.getLogger("freja").critical(
                "[FREJA] The stored JWT secret could not be decrypted (encryption key mismatch). "
                "A new secret is generated - existing logins must sign in again."
            )
        new_secret = secrets.token_urlsafe(32)
        encrypted = encrypt_value(new_secret)
        cur.execute(
            "INSERT OR REPLACE INTO api_keys (user_id, key_name, key_value) VALUES (1, 'freja_jwt_secret', ?)",
            (encrypted,),
        )
        conn.commit()
        conn.close()
        return new_secret
    except Exception as e:
        import logging
        logging.getLogger("freja").warning(
            f"JWT_SECRET not in the database yet ({e}); generated one that init_db() will persist."
        )
    import secrets
    JWT_SECRET_NEEDS_PERSIST = True
    return secrets.token_urlsafe(32)

DATABASE_URL = _get_database_url()
JWT_SECRET = _get_jwt_secret()
JWT_ALGORITHM = os.environ.get("JWT_ALGORITHM", "HS256")
JWT_EXPIRATION_MINUTES = int(os.environ.get("JWT_EXPIRATION_MINUTES", "10080")) # 7 days

# Meta Graph API version, shared by the Instagram service and its OAuth routes so the
# version is bumped in exactly one place. Overridable via env for testing new versions.
GRAPH_API_VERSION = os.environ.get("FREJA_GRAPH_API_VERSION", "v19.0")
GRAPH_BASE_URL = f"https://graph.facebook.com/{GRAPH_API_VERSION}"

# Seed/placeholder value written into keys.db for freja_eleven_apikey before a real ElevenLabs
# key is configured. client/js/ui-init.js has its own copy of this same literal (it clears a
# stale localStorage copy on load) - keep both in sync if this is ever rotated.
ELEVENLABS_PLACEHOLDER_KEY_HASH = "e4984cf824dd4f39f489d3dd4ed6f22518700d4ad0f9a8077a7915a85b23b81d"
