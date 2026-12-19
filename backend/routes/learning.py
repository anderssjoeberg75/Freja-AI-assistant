"""FastAPI routes for Freja's learning module and domain credentials management."""

import re
import json
from fastapi import APIRouter, Depends, HTTPException, Request
from backend.database import (
    delete_api_keys, find_api_keys_by_prefix, get_api_key, get_db_connection, set_api_key,
)
from backend.crypto_utils import decrypt_value
from backend.models import User
from backend.routes.auth import get_current_user_from_token, require_admin
from backend.errors import internal_error

router = APIRouter()


def _host_of(domain: str) -> str:
    """Lower-case host name of a domain or URL as typed by the user."""
    from urllib.parse import urlparse
    raw = (domain or "").strip().lower()
    host = urlparse(raw if "://" in raw else f"//{raw}").hostname or ""
    return host.rstrip(".")


def _clean_domain(domain: str) -> str:
    """Key-safe form of a domain: its host name with every other character replaced by '_'."""
    return re.sub(r"[^a-z0-9]", "_", _host_of(domain))

@router.get("/api/learning/list")
async def get_learned_list(_admin: User = Depends(require_admin)):
    """Returns a list of all learned knowledge entries."""
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT id, topic, summary, detailed_notes, sources, timestamp 
                FROM learned_knowledge 
                ORDER BY timestamp DESC
            ''')
            rows = cursor.fetchall()
            
        results = []
        for row in rows:
            sources_list = []
            try:
                if row[4]:
                    sources_list = json.loads(row[4])
            except Exception:
                pass
            results.append({
                "id": row[0],
                "topic": row[1],
                "summary": row[2],
                "detailed_notes": row[3],
                "sources": sources_list,
                "timestamp": row[5]
            })
        return results
    except Exception as e:
        raise internal_error("learning.get_learned_list", e, 500)

@router.delete("/api/learning/delete/{knowledge_id}")
async def delete_learned_entry(knowledge_id: int, _admin: User = Depends(require_admin)):
    """Deletes a learned knowledge entry by ID.

    learned_knowledge is shared (no user_id column) and is injected into every prompt, so only
    the administrator may delete from it (#28)."""
    if knowledge_id < -9223372036854775808 or knowledge_id > 9223372036854775807:
        raise HTTPException(status_code=400, detail="Invalid knowledge ID.")
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM learned_knowledge WHERE id = ?", (knowledge_id,))
            deleted = cursor.rowcount
            conn.commit()
        if not deleted:
            raise HTTPException(status_code=404, detail=f"No knowledge entry with ID {knowledge_id} was found.")
        return {"status": "success", "message": "Knowledge deleted."}
    except HTTPException:
        raise
    except Exception as e:
        raise internal_error("learning.delete_learned_entry", e, 500)

@router.get("/api/learning/credentials")
async def get_learning_credentials(current_user: User = Depends(get_current_user_from_token)):
    """Lists all domains configured with login credentials (passwords masked)."""
    if not current_user.is_active or current_user.id != 1:
        raise HTTPException(status_code=403, detail="Åtkomst nekad: Endast administratören kan läsa domäninloggningar.")
    try:
        # Prefix search across many key_names, through the same engine as get_api_key (#31).
        credentials = []
        for domain_key, domain_name in find_api_keys_by_prefix("login_domain_", owner_only=True):
            clean_domain = domain_key.replace("login_domain_", "")

            # Fetch user for this domain
            user_key = f"login_user_{clean_domain}"
            username = get_api_key(user_key) or ""
            credentials.append({
                "domain": domain_name,
                "clean_domain": clean_domain,
                "username": username,
                "password": "[MASKED]"
            })
        return credentials
    except Exception as e:
        raise internal_error("learning.get_learning_credentials", e, 500)

@router.post("/api/learning/credentials")
async def post_learning_credentials(request: Request, current_user: User = Depends(get_current_user_from_token)):
    """Saves or updates login credentials for a specific domain."""
    if not current_user.is_active or current_user.id != 1:
        raise HTTPException(status_code=403, detail="Åtkomst nekad: Endast administratören kan hantera domäninloggningar.")
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="The request body must be a JSON object.")
        fields = [body.get(k) or "" for k in ("domain", "username", "password")]
        if not all(isinstance(v, str) for v in fields):
            raise HTTPException(status_code=400, detail="Domain, username and password must be strings.")
        domain, username, password = (v.strip() for v in fields)
        
        if not domain or not username or not password:
            raise HTTPException(status_code=400, detail="Domain, username and password are required.")
            
        if len(domain) > 253 or len(username) > 256 or len(password) > 1024:
            raise HTTPException(status_code=400, detail="Domain, username or password is too long.")
        clean_domain = _clean_domain(domain)
        if not clean_domain:
            raise HTTPException(status_code=400, detail="Invalid domain.")
        # Different domains can normalise to the same key (a.b.com / a_b.com). Refuse to
        # overwrite credentials stored for a different domain (#75).
        existing = get_api_key(f"login_domain_{clean_domain}")
        if existing and _clean_domain(existing) == clean_domain and _host_of(existing) != _host_of(domain):
            raise HTTPException(
                status_code=409,
                detail=f"Credentials for a different domain ({existing}) already use this name. Delete them first.",
            )
        
        domain_key = f"login_domain_{clean_domain}"
        user_key = f"login_user_{clean_domain}"
        pass_key = f"login_pass_{clean_domain}"

        set_api_key(domain_key, domain)
        set_api_key(user_key, username)
        set_api_key(pass_key, password)

        return {"status": "success", "message": f"Credentials for {domain} saved."}
    except HTTPException:
        raise
    except ValueError:
        raise HTTPException(status_code=400, detail="The request body must be valid JSON.")
    except Exception as e:
        raise internal_error("learning.post_learning_credentials", e, 500)

@router.delete("/api/learning/credentials/{clean_domain}")
async def delete_learning_credentials(clean_domain: str, current_user: User = Depends(get_current_user_from_token)):
    """Deletes login credentials for a specific domain."""
    if not current_user.is_active or current_user.id != 1:
        raise HTTPException(status_code=403, detail="Åtkomst nekad: Endast administratören kan hantera domäninloggningar.")
    if not re.fullmatch(r"[a-z0-9_]{1,253}", clean_domain or ""):
        raise HTTPException(status_code=400, detail="Invalid domain key.")
    try:
        domain_key = f"login_domain_{clean_domain}"
        user_key = f"login_user_{clean_domain}"
        pass_key = f"login_pass_{clean_domain}"

        deleted = delete_api_keys([domain_key, user_key, pass_key])

        if not deleted:
            raise HTTPException(status_code=404, detail=f"No credentials were found for '{clean_domain}'.")
        return {"status": "success", "message": "Autentiseringsuppgifter raderade."}
    except HTTPException:
        raise
    except Exception as e:
        raise internal_error("learning.delete_learning_credentials", e, 500)
