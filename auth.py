"""Local authentication, roles, invites, and JWT cookie sessions."""

from __future__ import annotations

import hashlib
import math
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

ROLE_NONE = "NONE"
ROLE_VERIFIER = "VERIFIER"
ROLE_ADMIN = "ADMIN"
VALID_ROLES = (ROLE_NONE, ROLE_VERIFIER, ROLE_ADMIN)
INVITE_ROLES = (ROLE_VERIFIER, ROLE_ADMIN)

ISSUER = "text-tagger"
AUDIENCE = "text-tagger-ui"
SESSION_TTL_SECONDS = 12 * 60 * 60
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
PASSWORD_MIN = 12
PASSWORD_MAX = 128
PASSPHRASE_MIN = 16
PASSPHRASE_MAX = 256


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _session_secret() -> str:
    secret = os.environ.get("TEXT_TAGGER_SESSION_SECRET", "")
    if secret:
        return secret
    if os.environ.get("TEXT_TAGGER_ENV", "dev").strip().lower() == "prod":
        raise RuntimeError("TEXT_TAGGER_SESSION_SECRET is required in production")
    return "dev-only-insecure-text-tagger-session-secret"


def _validate_username(username: str) -> str:
    value = (username or "").strip()
    if not USERNAME_RE.match(value):
        raise ValueError("username must be 3-32 chars: letters, digits, dot, dash, underscore")
    return value


def _validate_password(password: str) -> str:
    if not isinstance(password, str) or not (PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
        raise ValueError(f"password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters")
    return password


def _validate_passphrase(passphrase: str) -> str:
    if not isinstance(passphrase, str) or not (PASSPHRASE_MIN <= len(passphrase) <= PASSPHRASE_MAX):
        raise ValueError(f"recovery passphrase must be {PASSPHRASE_MIN}-{PASSPHRASE_MAX} characters")
    return passphrase


def _validate_role(role: str, allowed: tuple[str, ...] = VALID_ROLES) -> str:
    value = (role or "").strip().upper()
    if value not in allowed:
        raise ValueError(f"role must be one of: {', '.join(allowed)}")
    return value


def _hash_matches(hasher: PasswordHasher, stored_hash: str, candidate: str) -> bool:
    try:
        return bool(hasher.verify(stored_hash, candidate))
    except (VerificationError, InvalidHashError):
        return False


class AuthStore:
    def __init__(self, path: str | Path, session_ttl: int = SESSION_TTL_SECONDS):
        self.path = Path(path)
        self.session_ttl = int(session_ttl)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), timeout=5, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.hasher = PasswordHasher()
        self._dummy_hash = self.hasher.hash(secrets.token_urlsafe(32))
        self._initialize()

    def _initialize(self) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    recovery_passphrase_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'NONE'
                        CHECK (role IN ('NONE','VERIFIER','ADMIN')),
                    is_active INTEGER NOT NULL DEFAULT 1,
                    session_version INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    jti TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked_at TEXT,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS invites (
                    code_hash TEXT PRIMARY KEY,
                    role TEXT NOT NULL CHECK (role IN ('VERIFIER','ADMIN')),
                    max_uses INTEGER NOT NULL DEFAULT 1,
                    used_count INTEGER NOT NULL DEFAULT 0,
                    expires_at INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    revoked_at TEXT
                )
                """
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS sessions_user_id ON sessions(user_id)"
            )

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    @staticmethod
    def _public_user(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "user_id": row["user_id"],
            "username": row["username"],
            "role": row["role"],
            "is_active": bool(row["is_active"]),
        }

    def create_user(
        self,
        username: str,
        password: str,
        recovery_passphrase: str,
        role: str = ROLE_NONE,
    ) -> dict[str, Any]:
        username = _validate_username(username)
        password = _validate_password(password)
        recovery_passphrase = _validate_passphrase(recovery_passphrase)
        role = _validate_role(role)
        now = utc_now()
        user_id = str(uuid.uuid4())
        password_hash = self.hasher.hash(password)
        recovery_hash = self.hasher.hash(recovery_passphrase)
        try:
            with self.lock, self.conn:
                self.conn.execute(
                    """
                    INSERT INTO users
                        (user_id, username, password_hash,
                         recovery_passphrase_hash, role, is_active,
                         session_version, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?)
                    """,
                    (user_id, username, password_hash, recovery_hash, role, now, now),
                )
        except sqlite3.IntegrityError as error:
            raise ValueError("username already exists") from error
        return self.get_user(user_id)  # type: ignore[return-value]

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return self._public_user(row) if row else None

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
            ).fetchone()
        return self._public_user(row) if row else None

    def list_users(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM users ORDER BY username COLLATE NOCASE"
            ).fetchall()
        return [self._public_user(row) for row in rows]

    def _require_user_row(self, username: str) -> sqlite3.Row:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
            ).fetchone()
        if not row:
            raise ValueError("user not found")
        return row

    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
            ).fetchone()
        if not row:
            try:
                self.hasher.verify(self._dummy_hash, password)
            except (VerificationError, InvalidHashError):
                pass
            return None
        try:
            self.hasher.verify(row["password_hash"], password)
        except (VerificationError, InvalidHashError):
            return None
        if not row["is_active"]:
            return None
        if self.hasher.check_needs_rehash(row["password_hash"]):
            self.set_login_password(row["username"], password, revoke_sessions=False)
        return self._public_user(row)

    def set_login_password(self, username: str, password: str, *, revoke_sessions: bool = True) -> dict[str, Any]:
        password = _validate_password(password)
        row = self._require_user_row(username)
        now = utc_now()
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE users SET password_hash = ?, session_version = session_version + 1, updated_at = ? WHERE user_id = ?",
                (self.hasher.hash(password), now, row["user_id"]),
            )
        if revoke_sessions:
            self.revoke_user_sessions(row["user_id"])
        return self.get_user(row["user_id"])  # type: ignore[return-value]

    def set_recovery_passphrase(self, username: str, passphrase: str, *, revoke_sessions: bool = True) -> dict[str, Any]:
        passphrase = _validate_passphrase(passphrase)
        row = self._require_user_row(username)
        now = utc_now()
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE users SET recovery_passphrase_hash = ?, session_version = session_version + 1, updated_at = ? WHERE user_id = ?",
                (self.hasher.hash(passphrase), now, row["user_id"]),
            )
        if revoke_sessions:
            self.revoke_user_sessions(row["user_id"])
        return self.get_user(row["user_id"])  # type: ignore[return-value]

    def set_role(self, username: str, role: str) -> dict[str, Any]:
        role = _validate_role(role)
        row = self._require_user_row(username)
        now = utc_now()
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE users SET role = ?, session_version = session_version + 1, updated_at = ? WHERE user_id = ?",
                (role, now, row["user_id"]),
            )
        self.revoke_user_sessions(row["user_id"])
        return self.get_user(row["user_id"])  # type: ignore[return-value]

    def set_active(self, username: str, active: bool) -> dict[str, Any]:
        row = self._require_user_row(username)
        now = utc_now()
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE users SET is_active = ?, session_version = session_version + 1, updated_at = ? WHERE user_id = ?",
                (1 if active else 0, now, row["user_id"]),
            )
        self.revoke_user_sessions(row["user_id"])
        return self.get_user(row["user_id"])  # type: ignore[return-value]

    def reset_password_with_passphrase(
        self,
        username: str,
        recovery_passphrase: str,
        new_password: str,
        new_recovery_passphrase: str | None = None,
    ) -> dict[str, Any] | None:
        row = self._require_user_row(username)
        try:
            self.hasher.verify(row["recovery_passphrase_hash"], recovery_passphrase)
        except (VerificationError, InvalidHashError):
            return None
        new_password = _validate_password(new_password)
        if _hash_matches(self.hasher, row["password_hash"], new_password):
            raise ValueError("new login password must differ from current password")
        new_recovery_hash = None
        if new_recovery_passphrase:
            new_recovery = _validate_passphrase(new_recovery_passphrase)
            if _hash_matches(
                self.hasher, row["recovery_passphrase_hash"], new_recovery,
            ):
                raise ValueError(
                    "new recovery passphrase must differ from current recovery passphrase"
                )
            new_recovery_hash = self.hasher.hash(new_recovery)
        now = utc_now()
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE users SET password_hash = ?, session_version = session_version + 1, updated_at = ? WHERE user_id = ?",
                (self.hasher.hash(new_password), now, row["user_id"]),
            )
            if new_recovery_hash is not None:
                self.conn.execute(
                    "UPDATE users SET recovery_passphrase_hash = ? WHERE user_id = ?",
                    (new_recovery_hash, row["user_id"]),
                )
        self.revoke_user_sessions(row["user_id"])
        return self.get_user(row["user_id"])

    def issue_session(self, user: dict[str, Any], ttl: int | None = None) -> tuple[str, int]:
        ttl = self.session_ttl if ttl is None else int(ttl)
        now = int(time.time())
        exp = now + ttl
        jti = secrets.token_urlsafe(32)
        with self.lock:
            row = self.conn.execute(
                "SELECT session_version FROM users WHERE user_id = ?", (user["user_id"],)
            ).fetchone()
            if not row:
                raise ValueError("user not found")
            with self.conn:
                self.conn.execute(
                    "INSERT INTO sessions (jti, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                    (jti, user["user_id"], utc_now(), exp),
                )
        claims = {
            "jti": jti,
            "sub": user["user_id"],
            "preferred_username": user["username"],
            "session_version": int(row["session_version"]),
            "iat": now,
            "exp": exp,
            "iss": ISSUER,
            "aud": AUDIENCE,
        }
        return jwt.encode(claims, _session_secret(), algorithm="HS256"), ttl

    def validate_session(self, token: str) -> dict[str, Any] | None:
        try:
            claims = jwt.decode(
                token,
                _session_secret(),
                algorithms=["HS256"],
                audience=AUDIENCE,
                issuer=ISSUER,
                options={"require": ["jti", "sub", "exp", "iat", "preferred_username"]},
            )
        except jwt.PyJWTError:
            return None
        now = int(time.time())
        with self.lock:
            session = self.conn.execute(
                "SELECT * FROM sessions WHERE jti = ?", (claims["jti"],)
            ).fetchone()
            if not session or session["revoked_at"] is not None:
                return None
            if int(session["expires_at"]) <= now:
                return None
            user = self.conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (claims["sub"],)
            ).fetchone()
        if not user or not user["is_active"]:
            return None
        if int(user["session_version"]) != int(claims.get("session_version", -1)):
            return None
        if user["username"] != claims.get("preferred_username"):
            return None
        return self._public_user(user)

    def revoke_session(self, jti: str) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE jti = ? AND revoked_at IS NULL",
                (utc_now(), jti),
            )

    def revoke_token(self, token: str) -> None:
        try:
            claims = jwt.decode(
                token,
                _session_secret(),
                algorithms=["HS256"],
                audience=AUDIENCE,
                issuer=ISSUER,
                options={"verify_exp": False, "verify_iat": False},
            )
        except jwt.PyJWTError:
            return
        jti = claims.get("jti")
        if isinstance(jti, str):
            self.revoke_session(jti)

    def revoke_user_sessions(self, user_id: str) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (utc_now(), user_id),
            )

    @staticmethod
    def hash_invite_code(code: str) -> str:
        return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()

    def create_invite(self, role: str, uses: int = 1, expires_seconds: int = 7 * 24 * 60 * 60) -> dict[str, Any]:
        role = _validate_role(role, INVITE_ROLES)
        uses = int(uses)
        if uses < 1:
            raise ValueError("uses must be at least 1")
        expires_seconds = int(expires_seconds)
        if expires_seconds < 1:
            raise ValueError("expiry must be positive")
        code = "txta_" + secrets.token_urlsafe(24)
        code_hash = self.hash_invite_code(code)
        now = int(time.time())
        with self.lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO invites
                    (code_hash, role, max_uses, used_count, expires_at, created_at)
                VALUES (?, ?, ?, 0, ?, ?)
                """,
                (code_hash, role, uses, now + expires_seconds, utc_now()),
            )
        return {"code": code, "role": role, "uses": uses, "expires_at": now + expires_seconds}

    def list_invites(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM invites ORDER BY created_at DESC"
            ).fetchall()
        return [
            {
                "role": row["role"],
                "max_uses": row["max_uses"],
                "used_count": row["used_count"],
                "expires_at": row["expires_at"],
                "created_at": row["created_at"],
                "revoked_at": row["revoked_at"],
            }
            for row in rows
        ]

    def revoke_invite(self, code: str) -> bool:
        code_hash = self.hash_invite_code(code)
        with self.lock, self.conn:
            cursor = self.conn.execute(
                "UPDATE invites SET revoked_at = ? WHERE code_hash = ? AND revoked_at IS NULL",
                (utc_now(), code_hash),
            )
        return cursor.rowcount > 0

    def register_with_invite(
        self,
        invite_code: str,
        username: str,
        password: str,
        recovery_passphrase: str,
    ) -> dict[str, Any]:
        username = _validate_username(username)
        password = _validate_password(password)
        recovery_passphrase = _validate_passphrase(recovery_passphrase)
        code_hash = self.hash_invite_code(invite_code)
        now = int(time.time())
        with self.lock, self.conn:
            invite = self.conn.execute(
                "SELECT * FROM invites WHERE code_hash = ?", (code_hash,)
            ).fetchone()
            if not invite or invite["revoked_at"] is not None:
                raise ValueError("invalid invitation code")
            if int(invite["expires_at"]) <= now:
                raise ValueError("invitation code expired")
            if int(invite["used_count"]) >= int(invite["max_uses"]):
                raise ValueError("invitation code already used")
            user_id = str(uuid.uuid4())
            created_at = utc_now()
            try:
                self.conn.execute(
                    """
                    INSERT INTO users
                        (user_id, username, password_hash,
                         recovery_passphrase_hash, role, is_active,
                         session_version, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?)
                    """,
                    (
                        user_id,
                        username,
                        self.hasher.hash(password),
                        self.hasher.hash(recovery_passphrase),
                        invite["role"],
                        created_at,
                        created_at,
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError("username already exists") from error
            self.conn.execute(
                "UPDATE invites SET used_count = used_count + 1 WHERE code_hash = ?",
                (code_hash,),
            )
        return self.get_user(user_id)  # type: ignore[return-value]


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = int(limit)
        self.window_seconds = int(window_seconds)
        self.lock = threading.Lock()
        self.entries: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.time()
        cutoff = now - self.window_seconds
        with self.lock:
            values = [value for value in self.entries.get(key, []) if value > cutoff]
            if len(values) >= self.limit:
                self.entries[key] = values
                return False
            values.append(now)
            self.entries[key] = values
            return True


class CooldownLimiter:
    def __init__(
        self,
        limit: int = 2,
        window_seconds: int = 20,
        cooldown_seconds: int = 60,
        clock=time.monotonic,
    ):
        self.limit = int(limit)
        self.window_seconds = int(window_seconds)
        self.cooldown_seconds = int(cooldown_seconds)
        self._clock = clock
        self.lock = threading.Lock()
        self.entries: list[float] = []
        self.cooldown_until = 0.0

    def allow(self) -> tuple[bool, int]:
        now = self._clock()
        with self.lock:
            if now < self.cooldown_until:
                return False, max(1, math.ceil(self.cooldown_until - now))

            cutoff = now - self.window_seconds
            self.entries = [value for value in self.entries if value > cutoff]
            if len(self.entries) >= self.limit:
                self.cooldown_until = now + self.cooldown_seconds
                self.entries.clear()
                return False, self.cooldown_seconds

            self.entries.append(now)
            return True, 0
