"""Accounts for a hosted instance: e-mail and password, registration only for listed
addresses, reset of a forgotten password by mail, and a guard that keeps every user inside
their own books. With `ALLOWED_EMAILS` empty, as on the owner's own machine, nothing here
is active and the app opens without a login.
"""

import base64
import hashlib
import hmac
import logging
import re
import secrets
import time
from collections import OrderedDict, deque
from datetime import UTC, datetime, timedelta
from threading import Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import mail
from app.config import settings
from app.crypto import signing_key
from app.db import SessionDep, get_engine
from app.models import (
    AnalysisRun,
    Chapter,
    Entity,
    Episode,
    Illustration,
    Image,
    PasswordReset,
    Project,
    Registration,
    RevokedSession,
    Scene,
    User,
)

COOKIE = "lorebook_session"
SESSION_SECONDS = 30 * 24 * 3600
RESET_SECONDS = 3600
RESET_COOLDOWN = 60  # one reset mail per address per minute
PASSWORD_MIN = 8
PASSWORD_MAX = 200
# Раздельные счётчики по действию и адресу клиента.
MAX_FAILURES = 8
WINDOW_SECONDS = 300
_failures: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
_lock = Lock()
logger = logging.getLogger("uvicorn.error.auth")
_last_reset_mail: dict[str, float] = {}
OPEN_PATHS = {
    "/api/health",
    "/api/session",
    "/api/login",
    "/api/logout",
    "/api/register",
    "/api/password/forgot",
    "/api/password/reset",
}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

router = APIRouter(prefix="/api", tags=["auth"])


class Credentials(BaseModel):
    email: str
    password: str


class Forgot(BaseModel):
    email: str


class Reset(BaseModel):
    token: str
    password: str


class Change(BaseModel):
    current_password: str
    new_password: str


class SessionInfo(BaseModel):
    accounts: bool  # false: no login at all (the owner's own machine)
    authenticated: bool
    email: str = ""
    is_admin: bool = False


def accounts_enabled() -> bool:
    return bool(settings.allowed_email_list)


# ---------- passwords and sessions ----------


_SCRYPT = (2**14, 8, 1)
_PREFIX = "scrypt:" + ":".join(map(str, _SCRYPT))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = _SCRYPT
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return _PREFIX + "$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        method, salt, digest = stored.split("$")
        if method == "scrypt":
            n, r, p = 2**14, 8, 1
        elif method.startswith("scrypt:"):
            n, r, p = map(int, method.split(":")[1:])
        else:
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=n, r=r, p=p, dklen=32
        )
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


_DUMMY_HASH = hash_password("not a real password")


def _sign(user: User, expires: int, nonce: str = "") -> str:
    # The end of the password hash is part of the message: a new password ends every session.
    message = f"{user.id}:{expires}:{user.password_hash[-16:]}".encode()
    if nonce:
        message += b":" + nonce.encode()
    return hmac.new(signing_key(), message, hashlib.sha256).hexdigest()


def _token(user: User) -> str:
    expires = int(time.time()) + SESSION_SECONDS
    nonce = secrets.token_hex(16)
    return f"{user.id}.{expires}.{_sign(user, expires, nonce)}.{nonce}"


def _set_cookie(request: Request, response: Response, user: User) -> None:
    behind_https = request.url.scheme == "https" or settings.public_url.startswith("https://")
    response.set_cookie(
        COOKIE,
        _token(user),
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=behind_https,
    )


def _user_from_cookie(request: Request, db: Session) -> User | None:
    user_id, _, rest = request.cookies.get(COOKIE, "").partition(".")
    expires, _, signed = rest.partition(".")
    signature, _, nonce = signed.partition(".")
    if (
        not re.fullmatch(r"[a-f0-9]{32}", user_id)
        or not re.fullmatch(r"[1-9][0-9]{0,10}", expires)
        or int(expires) < time.time()
    ):
        return None
    if not re.fullmatch(r"[a-f0-9]{64}", signature) or (not nonce and "." in signed):
        return None
    user = db.scalar(
        select(User).where(
            User.id == user_id,
            ~select(RevokedSession)
            .where(RevokedSession.token_hash == _digest(request.cookies[COOKIE]))
            .exists(),
        )
    )
    if user is None or not hmac.compare_digest(signature, _sign(user, int(expires), nonce)):
        return None
    return user


def is_admin(user: User) -> bool:
    return user.email in settings.owner_email_list


def _info(user: User | None) -> SessionInfo:
    if not accounts_enabled():
        return SessionInfo(accounts=False, authenticated=True, is_admin=True)
    if user is None:
        return SessionInfo(accounts=True, authenticated=False)
    return SessionInfo(accounts=True, authenticated=True, email=user.email, is_admin=is_admin(user))


def _digest(token: str) -> str:
    """Отпечаток одноразовой ссылки или сеанса для хранения в базе."""
    return hashlib.sha256(token.encode()).hexdigest()


def _check_throttle(request: Request, action: str) -> None:
    """Учитывает запрос до начала работы, в том числе при параллельных входах."""
    client = request.client.host if request.client else ""
    key = (action, client)
    with _lock:
        now = time.monotonic()
        while _failures and next(iter(_failures.values()))[-1] <= now - WINDOW_SECONDS:
            _failures.popitem(last=False)
        attempts = _failures.setdefault(key, deque())
        while attempts and attempts[0] <= now - WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= MAX_FAILURES:
            logger.warning("auth limited %s", action)
            raise HTTPException(429, "too_many_attempts")
        attempts.append(now)
        _failures.move_to_end(key)


def site_url() -> str:
    """Проверяет адрес приложения при включённых аккаунтах."""
    url = settings.public_url.strip().rstrip("/")
    parts = urlsplit(url)
    local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not parts.hostname
        or parts.username is not None
        or parts.path
        or parts.query
        or parts.fragment
        or parts.scheme != "https"
        and not (local and parts.scheme == "http")
        or "\\" in url
        or any(c.isspace() for c in url)
    ):
        raise ValueError("Invalid PUBLIC_URL")
    return url


def _email(raw: str) -> str:
    email = raw.strip().lower()
    if not EMAIL.match(email) or len(email) > 320:
        raise HTTPException(422, "bad_email")
    return email


def _password(raw: str) -> str:
    if not PASSWORD_MIN <= len(raw) <= PASSWORD_MAX:
        raise HTTPException(422, "weak_password")
    return raw


# ---------- the guard in front of every API call ----------

_OWNED = {
    "chapters": Chapter,
    "entities": Entity,
    "images": Image,
    "scenes": Scene,
    "episodes": Episode,
    "illustrations": Illustration,
}
_PATH = re.compile(
    r"^/api/(projects|chapters|entities|images|scenes|episodes|illustrations|analysis)/([^/]+)"
)


def _owner_denied(db: Session, user: User, path: str) -> bool:
    """True when the path names something that belongs to another user's book."""
    match = _PATH.match(path)
    if match is None:
        return False
    kind, key = match.groups()
    if kind == "projects":
        project = db.get(Project, key)
    else:
        row = db.get(AnalysisRun if kind == "analysis" else _OWNED[kind], key)
        project = db.get(Project, row.project_id) if row is not None else None
    if project is None:
        return False  # the route answers "not found" itself
    if project.owner_id is None:
        return not is_admin(user)
    return project.owner_id != user.id


async def require_login(request: Request, call_next):
    """Middleware: every API call except the login ones needs a session, settings of the
    model connections are for administrators, and a book is open to its owner only."""
    path = request.url.path
    request.state.user_id = None
    request.state.is_admin = True  # without accounts there is one person
    if not path.startswith("/api/"):
        return await call_next(request)
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None:
        expected = site_url() if accounts_enabled() else str(request.base_url).rstrip("/")
        if origin != expected:
            return JSONResponse({"detail": "origin_denied"}, status_code=403)
    if not accounts_enabled() or path in OPEN_PATHS:
        return await call_next(request)
    # The database is reached from a worker thread. Waiting for a pooled connection here,
    # on the event loop, would stop every other request, including the ones that are
    # about to give their connections back: the whole site would hang.
    refused = await run_in_threadpool(_check_access, request)
    if refused is not None:
        return refused
    return await call_next(request)


def _check_access(request: Request) -> JSONResponse | None:
    path = request.url.path
    with Session(get_engine()) as db:
        user = _user_from_cookie(request, db)
        if user is None:
            return JSONResponse({"detail": "login_required"}, status_code=401)
        admin_only = path.startswith("/api/connections")
        # Everyone may read the list of connections and the model catalogue of one, to pick
        # their own model; changing or testing a connection stays with the administrator.
        reading = request.method in ("GET", "HEAD")
        parts = path.rstrip("/").split("/")
        readable = reading and (
            parts == ["", "api", "connections"]
            or (
                len(parts) == 5 and parts[:3] == ["", "api", "connections"] and parts[4] == "models"
            )
        )
        if admin_only and not is_admin(user) and not readable:
            return JSONResponse({"detail": "admin_only"}, status_code=403)
        if _owner_denied(db, user, path):
            return JSONResponse({"detail": "project_not_found"}, status_code=404)
        request.state.user_id = user.id
        request.state.is_admin = is_admin(user)
    return None


# ---------- routes ----------


@router.get("/health")
def health() -> dict[str, bool]:
    """For the container healthcheck: the process answers. It does not touch the database,
    so a moment of a busy pool does not take the whole site off the proxy."""
    return {"ok": True}


@router.get("/session")
def session_info(request: Request, session: SessionDep) -> SessionInfo:
    return _info(_user_from_cookie(request, session) if accounts_enabled() else None)


@router.post("/register")
def register(body: Forgot, request: Request, tasks: BackgroundTasks) -> dict[str, bool]:
    """Отправляет приглашение выбрать пароль только владельцу адреса."""
    return _request_link(request, tasks, body.email, registering=True)


def _register(session: Session, email: str, password: str) -> User:
    """Создаёт учётную запись после подтверждения почты."""
    if email not in settings.allowed_email_list:
        raise HTTPException(400, "reset_link_invalid")
    user = session.scalar(
        insert(User)
        .values(email=email, password_hash=hash_password(password))
        .on_conflict_do_nothing()
        .returning(User)
    )
    if user is None:
        raise HTTPException(400, "reset_link_invalid")
    owners = settings.owner_email_list
    if owners and email == owners[0]:
        session.execute(update(Project).where(Project.owner_id.is_(None)).values(owner_id=user.id))
    session.execute(delete(Registration).where(Registration.email == email))
    return user


@router.post("/login")
def login(
    body: Credentials, request: Request, response: Response, session: SessionDep
) -> SessionInfo:
    if not accounts_enabled():
        return _info(None)
    email = body.email.strip().lower()
    _check_throttle(request, "login")
    user = session.scalar(select(User).where(User.email == email))
    # Same work whether or not the address exists, so timing does not tell.
    valid = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid:
        logger.info("auth login failed")
        raise HTTPException(401, "wrong_credentials")
    if not user.password_hash.startswith(_PREFIX + "$"):
        changed = session.execute(
            update(User)
            .where(User.id == user.id, User.password_hash == user.password_hash)
            .values(password_hash=hash_password(body.password))
        )
        if not changed.rowcount:
            raise HTTPException(401, "wrong_credentials")
        session.commit()
    logger.info("auth login succeeded")
    _set_cookie(request, response, user)
    return _info(user)


@router.post("/logout")
def logout(request: Request, response: Response, session: SessionDep) -> SessionInfo:
    """Завершает текущий сеанс, сохраняя входы с других устройств."""
    if accounts_enabled() and _user_from_cookie(request, session):
        token = request.cookies[COOKIE]
        expires = datetime.fromtimestamp(int(token.split(".")[1]), UTC)
        session.execute(
            delete(RevokedSession).where(RevokedSession.expires_at <= datetime.now(UTC))
        )
        session.execute(
            insert(RevokedSession)
            .values(token_hash=_digest(token), expires_at=expires)
            .on_conflict_do_nothing()
        )
        session.commit()
        logger.info("auth logout")
    response.delete_cookie(COOKIE)
    return SessionInfo(accounts=accounts_enabled(), authenticated=not accounts_enabled())


def _request_link(
    request: Request, tasks: BackgroundTasks, raw: str, *, registering: bool
) -> dict[str, bool]:
    """Возвращает одинаковый ответ до проверки наличия учётной записи."""
    if not accounts_enabled():
        raise HTTPException(404, "accounts_disabled")
    action = "register" if registering else "forgot"
    _check_throttle(request, action)
    email = _email(raw)
    if not mail.configured():
        raise HTTPException(503, "mail_unavailable")
    tasks.add_task(_send_link, email, registering, site_url())
    return {"ok": True}


def _send_link(email: str, registering: bool, url: str) -> None:
    """Готовит одноразовую ссылку и освобождает соединение до отправки письма."""
    with Session(get_engine()) as db:
        user = db.scalar(select(User).where(User.email == email))
        if registering:
            if user is not None or email not in settings.allowed_email_list:
                return
        elif user is None:
            return
        key = ("register:" if registering else "reset:") + email
        with _lock:
            now = time.monotonic()
            if now - _last_reset_mail.get(key, -RESET_COOLDOWN) < RESET_COOLDOWN:
                return
            _last_reset_mail[key] = now
        token = secrets.token_urlsafe(32)
        expires = datetime.now(UTC) + timedelta(seconds=RESET_SECONDS)
        if registering:
            db.execute(delete(Registration).where(Registration.expires_at <= datetime.now(UTC)))
            db.add(Registration(email=email, token_hash=_digest(token), expires_at=expires))
        else:
            db.add(PasswordReset(user_id=user.id, token_hash=_digest(token), expires_at=expires))
        db.commit()
    action = "registration" if registering else "password reset"
    logger.info("auth %s link issued", action)
    mail.send(
        email,
        f"Lorebook: {action}",
        f"Open this link to choose a password (valid for 1 hour):\n\n{url}/reset#token={token}\n\n"
        "If you did not ask for it, ignore this message.",
    )


@router.post("/password/forgot")
def forgot_password(body: Forgot, request: Request, tasks: BackgroundTasks) -> dict[str, bool]:
    """Запрашивает ссылку для существующей учётной записи."""
    return _request_link(request, tasks, body.email, registering=False)


@router.post("/password/reset")
def reset_password(
    body: Reset, request: Request, response: Response, session: SessionDep
) -> SessionInfo:
    """Устанавливает пароль по одноразовой ссылке."""
    if not accounts_enabled():
        raise HTTPException(404, "accounts_disabled")
    _check_throttle(request, "reset")
    password = _password(body.password)
    digest = _digest(body.token)
    now = datetime.now(UTC)
    registration = session.get(Registration, digest, with_for_update=True)
    if registration is not None and registration.expires_at > now:
        user = _register(session, registration.email, password)
    else:
        user = session.scalar(
            select(User)
            .join(PasswordReset)
            .where(PasswordReset.token_hash == digest, PasswordReset.expires_at > now)
            .with_for_update(of=User)
        )
        if user is None or not session.scalar(
            select(PasswordReset.id).where(PasswordReset.token_hash == digest)
        ):
            raise HTTPException(400, "reset_link_invalid")
        user.password_hash = hash_password(password)
        session.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    session.commit()
    logger.info("auth password set")
    _set_cookie(request, response, user)
    return _info(user)


@router.post("/password/change")
def change_password(
    body: Change, request: Request, response: Response, session: SessionDep
) -> SessionInfo:
    if not accounts_enabled():
        raise HTTPException(404, "accounts_disabled")
    user = session.get(User, request.state.user_id) if request.state.user_id else None
    if user is None:
        raise HTTPException(401, "login_required")
    _check_throttle(request, "change")
    if not verify_password(body.current_password, user.password_hash):
        # Not 401: that would make the page think the session ended.
        raise HTTPException(400, "wrong_password")
    user.password_hash = hash_password(_password(body.new_password))
    session.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    session.commit()
    _set_cookie(request, response, user)  # the old session ended with the old password
    return _info(user)
