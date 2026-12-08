"""PostgreSQL user authentication and session management mixin (PBKDF2-HMAC-SHA256)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any, Optional

from src.schemas.common import utc_now_iso


class AuthStoreMixin:
    """Provides salted PBKDF2 password hashing and PostgreSQL user/session CRUD for StateStore."""

    @staticmethod
    def _hash_password(password: str) -> str:
        salt = secrets.token_hex(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return f"pbkdf2_sha256$120000${salt}${dk.hex()}"

    @staticmethod
    def _verify_password(password: str, stored_hash: str) -> bool:
        try:
            alg, iter_s, salt, digest_hex = stored_hash.split("$", 3)
            if alg != "pbkdf2_sha256":
                return False
            dk = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt.encode("utf-8"),
                int(iter_s),
            )
            return hmac.compare_digest(dk.hex(), digest_hex)
        except Exception:
            return False

    @staticmethod
    def _public_user(row: Any) -> dict[str, Any]:
        d = dict(row)
        d.pop("password_hash", None)
        return d

    def create_user(
        self,
        *,
        full_name: str,
        email: str,
        password: str,
        role_title: str = "",
        company: str = "",
    ) -> dict[str, Any]:
        norm_email = email.strip().lower()
        now = utc_now_iso()
        user_id = f"USR-{secrets.token_hex(5).upper()}"
        pw_hash = self._hash_password(password)
        with self.transaction(immediate=True) as conn:  # type: ignore[attr-defined]
            existing = conn.execute("SELECT user_id FROM users WHERE email = ?", (norm_email,)).fetchone()
            if existing:
                raise ValueError("An account with this email already exists.")
            conn.execute(
                """
                INSERT INTO users (user_id, full_name, email, role_title, company, password_hash, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, full_name.strip(), norm_email, role_title.strip(), company.strip(), pw_hash, now, now),
            )
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return self._public_user(row)

    def authenticate_user(self, *, email: str, password: str) -> Optional[dict[str, Any]]:
        ident = email.strip().lower()
        if not ident:
            return None
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            rows = conn.execute(
                "SELECT * FROM users WHERE LOWER(email) = ? OR LOWER(full_name) = ? ORDER BY CASE WHEN LOWER(email) = ? THEN 0 ELSE 1 END",
                (ident, ident, ident),
            ).fetchall()
            for row in rows:
                if self._verify_password(password, row["password_hash"]):
                    return self._public_user(row)
            return None
        finally:
            conn.close()

    def ensure_demo_user(
        self,
        *,
        full_name: str = "ProjectManager",
        email: str = "coordinator@carebridge.com",
        password: str = "CoordinatorPass123!",
        role_title: str = "Project Manager",
        company: str = "Atlas Cloud Infrastructure",
    ) -> dict[str, Any]:
        """Ensure the shared hackathon evaluator demo account exists with usable credentials."""
        norm_email = email.strip().lower()
        with self.transaction(immediate=True) as conn:  # type: ignore[attr-defined]
            row = conn.execute(
                "SELECT * FROM users WHERE LOWER(email) = ? OR LOWER(full_name) = ? ORDER BY CASE WHEN LOWER(email) = ? THEN 0 ELSE 1 END",
                (norm_email, full_name.strip().lower(), norm_email),
            ).fetchone()
            if row:
                return self._public_user(row)
        return self.create_user(
            full_name=full_name,
            email=norm_email,
            password=password,
            role_title=role_title,
            company=company,
        )

    def create_user_session(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = utc_now_iso()
        with self.transaction() as conn:  # type: ignore[attr-defined]
            conn.execute(
                "INSERT INTO user_sessions (token, user_id, created_at) VALUES (?, ?, ?)",
                (token, user_id, now),
            )
        return token

    def get_user_by_token(self, token: str) -> Optional[dict[str, Any]]:
        if not token:
            return None
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            row = conn.execute(
                """
                SELECT u.*
                FROM user_sessions s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            return self._public_user(row) if row else None
        finally:
            conn.close()

    def delete_user_session(self, token: str) -> bool:
        if not token:
            return False
        with self.transaction() as conn:  # type: ignore[attr-defined]
            cur = conn.execute("DELETE FROM user_sessions WHERE token = ?", (token,))
            return cur.rowcount > 0
