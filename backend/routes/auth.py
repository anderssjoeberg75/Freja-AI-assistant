"""Authentication routes for multi-user user management and JWT issuance."""

import datetime
import collections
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

router = APIRouter(prefix="/api/auth", tags=["auth"])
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


def get_current_user_from_token(request: Request, token: str | None = Depends(oauth2_scheme)) -> User:
    if token:
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
            user_id = int(payload.get("sub"))
        except (jwt.PyJWTError, ValueError, TypeError):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token"
            )

        with get_db_session() as db:
            user = db.query(User).filter(User.id == user_id, User.is_active == 1).first()
            if not user:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User not found"
                )
            return user

    # Support master token authentication via X-Freja-Token or localhost bypass for admin user (user_id = 1)
    if request:
        from backend.middleware.auth import is_local_bypass
        if is_local_bypass(request):
            with get_db_session() as db:
                user = db.query(User).filter(User.id == 1, User.is_active == 1).first()
                if not user:
                    user = User(id=1, email="admin@freja.local", password_hash="", name="Admin", is_active=1)
                return user

        # Header only: a token in the URL leaks into server/proxy logs, browser history and Referer.
        freja_token = request.headers.get("X-Freja-Token")
        if freja_token:
            try:
                from backend.database import get_api_key
                expected = get_api_key("freja_access_token")
                import secrets
                if expected and secrets.compare_digest(freja_token.strip(), expected.strip()):
                    with get_db_session() as db:
                        user = db.query(User).filter(User.id == 1, User.is_active == 1).first()
                        if not user:
                            user = User(id=1, email="admin@freja.local", password_hash="", name="Admin", is_active=1)
                        return user
            except Exception:
                pass

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required"
    )


def get_current_user(token: str | None = Depends(oauth2_scheme)) -> User:
    """Dependency that returns the authenticated User from JWT token, or falls back to user_id=1 for single-tenant mode.

    A token that was supplied but is invalid, expired or belongs to an inactive/unknown user is
    rejected with 401 rather than silently resolved to the admin account (issue #3). The
    middleware has already authenticated callers that send no token."""
    if token:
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

    # Fallback to default primary user (user_id = 1) for backward compatibility
    with get_db_session() as db:
        user = db.query(User).filter(User.id == 1).first()
        if not user:
            user = User(id=1, email="admin@freja.local", password_hash="", name="Admin", is_active=1)
        return user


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
    import secrets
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
    return bool(expected) and secrets.compare_digest(supplied, expected)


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
    print(f"[AUTH] Reserved administrator account row (user id {owner.id}) before the first registration.")


@router.post("/register", response_model=TokenResponse)
def register(req: RegisterRequest, request: Request):
    if not _registration_allowed(request):
        raise HTTPException(
            status_code=403,
            detail="Registration is disabled. Ask the administrator to create an account.",
        )
    from backend.middleware.auth import _client_ip
    ip = _client_ip(request)
    _check_auth_rate_limit(f"register:{ip}", max_attempts=5, window_secs=300)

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
            print("[AUTH] Refused registration: the new account would have received admin user id 1.")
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


@router.get("/me")
def get_me(user: User = Depends(get_current_user_from_token)):
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "created_at": user.created_at
    }
