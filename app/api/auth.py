"""Local first-run setup and revocable recruiter sessions for one shared workspace."""
import hashlib
import hmac
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import ForeignKey, String, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db.base import Base
from app.db.session import get_db
from app.settings import settings

COOKIE = "shortlist_session"
LIFETIME = 8 * 3600


class Recruiter(Base):
    __tablename__ = "recruiters"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))


class LoginSession(Base):
    __tablename__ = "login_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    recruiter_id: Mapped[int] = mapped_column(ForeignKey("recruiters.id"))
    expires: Mapped[int]


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.@-]{3,80}$")
    password: SecretStr = Field(min_length=12, max_length=200)


def same_origin(request: Request):
    origin = request.headers.get("origin")
    if request.method != "GET" and origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Cross-origin request denied")


router = APIRouter(prefix="/auth", tags=["authentication"], dependencies=[Depends(same_origin)])


def hash_password(password: str, salt: str) -> str:
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=3,
                         maxmem=64 * 1024 * 1024, dklen=32)
    return salt + ":" + key.hex()


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current(request: Request, db: Session) -> Recruiter | None:
    token = request.cookies.get(COOKIE)
    session = db.get(LoginSession, digest(token)) if token else None
    if session and session.expires > time.time():
        return db.get(Recruiter, session.recruiter_id)
    return None


def require_recruiter(request: Request, response: Response, db: Session = Depends(get_db),
                      _=Depends(same_origin)) -> Recruiter:
    recruiter = current(request, db)
    if not recruiter:
        raise HTTPException(401, "Please sign in to continue.")
    response.headers["Cache-Control"] = "private, no-store"
    return recruiter


def can_setup(request: Request, db: Session) -> bool:
    local = {"localhost", "127.0.0.1", "::1"}
    return bool(settings.environment == "development" and request.client and
                request.client.host in local and request.url.hostname in local and
                db.scalar(select(Recruiter.id).limit(1)) is None)


@router.get("/session")
def session_status(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    user = current(request, db)
    return {"username": user.username if user else None, "setup": can_setup(request, db)}


def start_session(user: Recruiter, db: Session, response: Response):
    token = secrets.token_urlsafe(32)
    db.execute(delete(LoginSession).where(LoginSession.expires <= int(time.time())))
    db.add(LoginSession(digest=digest(token), recruiter_id=user.id, expires=int(time.time())+LIFETIME))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=LIFETIME, httponly=True, samesite="strict",
                        secure=settings.environment != "development")
    return {"username": user.username}


@router.post("/setup", status_code=201)
def setup(payload: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    if not can_setup(request, db):
        raise HTTPException(403, "First-time setup is closed.")
    # Reserve a single bootstrap ID outside the database's generated positive IDs.
    user = Recruiter(id=-1, username=payload.username.lower(),
                     password_hash=hash_password(payload.password.get_secret_value(), secrets.token_hex(16)))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Account already created. Sign in instead.")
    return start_session(user, db, response)


@router.post("/login")
def login(payload: Credentials, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(Recruiter).where(Recruiter.username == payload.username.lower()))
    salt = user.password_hash.split(":")[0] if user else secrets.token_hex(16)
    actual = hash_password(payload.password.get_secret_value(), salt)
    if not user or not hmac.compare_digest(user.password_hash, actual):
        raise HTTPException(401, "Incorrect username or password.")
    return start_session(user, db, response)


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    db.execute(delete(LoginSession).where(LoginSession.digest == digest(request.cookies.get(COOKIE, ""))))
    db.commit()
    response.delete_cookie(COOKIE)
    return {"signed_out": True}
