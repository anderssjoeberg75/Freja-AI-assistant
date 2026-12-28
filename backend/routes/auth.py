"""Authentication routes for multi-user user management and JWT issuance."""

import datetime
import collections
import logging
import time
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import text
import bcrypt
import jwt

from backend.config import JWT_SECRET, JWT_ALGORITHM, JWT_EXPIRATION_MINUTES
from backend.database import get_db_session
from backend.models import User
from backend.middleware.auth import _token_matches

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger("freja.auth")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)

_auth_failures = collections.defaultdict(list)  # key -> list of failure timestamps
_AUTH_FAILURE_WINDOW_SECS = 300
_AUTH_FAILURE_MAX_KEYS = 5000


def _prune_auth_failures(now: float) -> None:
    """Drops keys whose failures are all outside the window, so the map can't grow with every
    distinct IP over the server's uptime (#14). Hard cap as a backstop."""
    for key in [k for k, ts in _auth_failures.items() if not ts or now - ts[-1] >= _AUTH_FAILURE_WINDOW_SECS]:
        del _auth_failures[key]
    if len(_auth_failures) > _AUTH_FAILURE_MAX_KEYS:
        _auth_failures.clear()


def _check_auth_rate_limit(key: str, max_attempts: int = 10, window_secs: int = _AUTH_FAILURE_WINDOW_SECS):
    now = time.time()
    _prune_auth_failures(now)
    attempts = [t for t in _auth_failures.get(key, []) if now - t < window_secs]
    if attempts:
        _auth_failures[key] = attempts
    if len(attempts) >= max_attempts:
        raise HTTPException(
            status_code=429,
            detail="Too many failed authentication attempts. Please try again in a few minutes."
        )


def _record_auth_failure(key: str):
    _auth_failures[key].append(time.time())


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, description="Password must be at least 8 characters long")
    name: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    email: str


def hash_password(password: str) -> str:
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


# A real bcrypt hash used to spend the same time on unknown emails and unusable hashes, so
# the response time doesn't reveal whether an account exists (#14).
_DUMMY_PASSWORD_HASH = bcrypt.hashpw(b"freja-timing-equaliser", bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    """True only for a matching bcrypt hash. An empty or malformed hash (e.g. the placeholder
    admin row created with password_hash="") is a failed login, never a 500 (#14)."""
    pwd_bytes = plain_password.encode("utf-8")
    try:
        if hashed_password:
            return bcrypt.checkpw(pwd_bytes, hashed_password.encode("utf-8"))
    except ValueError:
        pass
    bcrypt.checkpw(pwd_bytes, _DUMMY_PASSWORD_HASH.encode("utf-8"))
    return False


def create_access_token(user_id: int, email: str) -> str:
    expire = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=JWT_EXPIRATION_MINUTES)
    payload = {
        "sub": str(user_id),
        "email": email,
        "exp": expire
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def _decode_jwt_user(token: str) -> User:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = int(payload.get("sub"))
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    with get_db_session() as db:
        user = db.query(User).filter(User.id == user_id, User.is_active == 1).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
        return user


def _owner_user() -> User:
    """The administrator row (user id 1) for callers authenticated as the owner.

    Only used after the master X-Freja-Token or the opt-in loopback bypass has been verified.
    The row is created persistently (with an unusable random password) instead of handing out
    an in-memory User, and a deactivated owner is rejected rather than resurrected (#96, #97).
    """
    with get_db_session() as db:
        user = db.query(User).filter(User.id == 1).first()
        if user is None:
            import secrets
            from sqlalchemy.exc import IntegrityError
            db.add(User(
                id=1,
                email="admin@freja.local",
                password_hash=hash_password(secrets.token_urlsafe(32)),
                name="Admin",
                created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                is_active=1,
            ))
            try:
                db.commit()
                logger.info("[AUTH] Created the administrator account row (user id 1) for the owner.")
            except IntegrityError:
                # The HUD's parallel boot requests can race to create the row on a fresh
                # install; the loser just reads the winner's row instead of failing (#148).
                db.rollback()
                logger.info("[AUTH] Administrator row was created concurrently; using it.")
            user = db.query(User).filter(User.id == 1).first()
        if user is None or not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
        return user


def _resolve_user(request: Request | None, token: str | None) -> User:
    """Authenticates a request: a Bearer JWT, the master X-Freja-Token header, or the opt-in
    loopback bypass. Anything else is 401 - there is no silent fallback to the admin (#73, #97)."""
    if token:
        return _decode_jwt_user(token)

    if request is not None:
        from backend.middleware.auth import is_local_bypass
        if is_local_bypass(request):
            return _owner_user()

        # Header only: a token in the URL leaks into server/proxy logs, browser history and Referer.
        freja_token = (request.headers.get("X-Freja-Token") or "").strip()
        if freja_token:
            from backend.database import get_api_key
            expected = (get_api_key("freja_access_token") or "").strip()
            if expected and _token_matches(freja_token, expected):
                return _owner_user()

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")


def get_current_user_from_token(request: Request, token: str | None = Depends(oauth2_scheme)) -> User:
    return _resolve_user(request, token)


def get_current_user(request: Request, token: str | None = Depends(oauth2_scheme)) -> User:
    """Dependency that returns the authenticated User.

    A token that was supplied but is invalid, expired or belongs to an inactive/unknown user is
    rejected with 401. Without a token only the master X-Freja-Token or the explicitly enabled
    loopback bypass resolve to the administrator; there is no unauthenticated fallback (#73)."""
    return _resolve_user(request, token)


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Dependency for routes only the administrator (user id 1) may call."""
    if not user.is_active or user.id != 1:
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user


def _registration_allowed(request: Request) -> bool:
    """Self-service sign-up is closed by default.

    /api/auth/register is exempt from FrejaAuthMiddleware, and the middleware accepts ANY
    valid JWT for the rest of /api/. Open registration therefore handed every network caller
    a token that unlocked the tool, LLM-proxy and status endpoints. Registration now needs
    either FREJA_ALLOW_REGISTRATION=true or the master X-Freja-Token (admin creating users).
    """
    import os
    if os.environ.get("FREJA_ALLOW_REGISTRATION", "").lower() in ("true", "1", "yes"):
        return True
    supplied = (request.headers.get("X-Freja-Token") or "").strip()
    if not supplied:
        return False
    try:
        from backend.database import get_api_key
        expected = (get_api_key("freja_access_token") or "").strip()
    except Exception:
        return False
    return bool(expected) and _token_matches(supplied, expected)


def _reserve_admin_user_id(db) -> None:
    """Make sure user id 1 (the administrator, see require_admin) is never given to a sign-up.

    Nothing seeds the owner's row: master-token/localhost callers are mapped to an in-memory
    User(id=1). On a fresh install the users table is empty, so the first registered account
    received id 1 from autoincrement and silently became administrator (full /api/keys
    unmask, system routes, ...). When the table is empty we insert a placeholder owner row
    first so it takes id 1; its password is a random secret nobody knows.
    """
    import secrets
    if db.query(User).first() is not None:
        return
    owner = User(
        email="admin@freja.local",
        password_hash=hash_password(secrets.token_urlsafe(32)),
        name="Admin",
        created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        is_active=1,
    )
    db.add(owner)
    db.flush()
    logger.info("[AUTH] Reserved administrator account row (user id %s) before the first registration.", owner.id)


@router.post("/register", response_model=TokenResponse)
def register(req: RegisterRequest, request: Request):
    from backend.middleware.auth import _client_ip
    ip = _client_ip(request)
    _check_auth_rate_limit(f"register:{ip}", max_attempts=5, window_secs=300)
    if not _registration_allowed(request):
        if (request.headers.get("X-Freja-Token") or "").strip():
            _record_auth_failure(f"register:{ip}")
        raise HTTPException(
            status_code=403,
            detail="Registration is disabled. Ask the administrator to create an account.",
        )

    email_clean = req.email.strip().lower()
    if not email_clean or not req.password:
        _record_auth_failure(f"register:{ip}")
        raise HTTPException(status_code=400, detail="Email and password are required.")

    with get_db_session() as db:
        existing = db.query(User).filter(User.email == email_clean).first()
        if existing:
            _record_auth_failure(f"register:{ip}")
            raise HTTPException(status_code=400, detail="This email address is already registered.")

        _reserve_admin_user_id(db)

        user = User(
            email=email_clean,
            password_hash=hash_password(req.password),
            name=req.name or email_clean.split("@")[0],
            created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            is_active=1
        )
        db.add(user)
        db.flush()
        if user.id == 1:
            # Never hand out the administrator id to a registered account.
            db.rollback()
            logger.warning("[AUTH] Refused registration: the new account would have received admin user id 1.")
            raise HTTPException(status_code=500, detail="Could not create the account safely.")
        db.commit()
        db.refresh(user)

        token = create_access_token(user.id, user.email)
        return TokenResponse(
            access_token=token,
            user_id=user.id,
            email=user.email
        )


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, request: Request):
    from backend.middleware.auth import _client_ip
    ip = _client_ip(request)
    _check_auth_rate_limit(f"login:{ip}", max_attempts=10, window_secs=300)

    email_clean = req.email.strip().lower()
    with get_db_session() as db:
        user = db.query(User).filter(User.email == email_clean).first()
        # Always run one bcrypt check, also for an unknown email (#14).
        password_ok = verify_password(req.password, user.password_hash if user else None)
        if not user or not password_ok:
            _record_auth_failure(f"login:{ip}")
            raise HTTPException(status_code=401, detail="Incorrect email or password.")
        if not user.is_active:
            raise HTTPException(status_code=403, detail="Account disabled.")

        token = create_access_token(user.id, user.email)
        return TokenResponse(
            access_token=token,
            user_id=user.id,
            email=user.email
        )


class UnlockRequest(BaseModel):
    access_token: str = Field(min_length=1, max_length=512)


@router.post("/verify-unlock")
def verify_unlock(req: UnlockRequest, request: Request, user: User = Depends(get_current_user_from_token)):
    """Checks the access token typed on the HUD's Face Lock screen (#58).

    The manual unlock used to open the HUD with no credential at all. The comparison is
    constant-time and failures count towards the same rate limit as logins."""
    from backend.database import get_api_key
    from backend.middleware.auth import _client_ip
    ip = _client_ip(request)
    _check_auth_rate_limit(f"unlock:{ip}", max_attempts=5, window_secs=300)
    expected = (get_api_key("freja_access_token") or "").strip()
    if not expected or not _token_matches(req.access_token.strip(), expected):
        _record_auth_failure(f"unlock:{ip}")
        raise HTTPException(status_code=401, detail="Wrong access token.")
    return {"status": "unlocked"}


@router.get("/me")
def get_me(user: User = Depends(get_current_user_from_token)):
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "created_at": user.created_at
    }
