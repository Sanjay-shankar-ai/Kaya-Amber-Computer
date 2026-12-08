"""User authentication & registration routes (SQLite-backed)."""
from __future__ import annotations

from typing import Any, Optional

from src.api.starlette_router import APIRouter, HTTPException, Header
from pydantic import BaseModel, Field


class RegisterUserRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=6, max_length=200)
    role_title: str = Field(default="", max_length=100)
    company: str = Field(default="", max_length=120)


class LoginUserRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=180)
    password: str = Field(..., min_length=1, max_length=200)


def _extract_bearer_token(authorization: Optional[str]) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


def build_auth_router(runtime: Any) -> APIRouter:
    """Create /api/auth/* router bound to the active AppRuntime."""
    router = APIRouter()

    @router.post("/api/auth/register")
    def register_user(req: RegisterUserRequest) -> dict[str, Any]:
        if "@" not in req.email or "." not in req.email.split("@")[-1]:
            raise HTTPException(status_code=400, detail="Please enter a valid email address.")
        try:
            user = runtime.orchestrator.store.create_user(
                full_name=req.full_name,
                email=req.email,
                password=req.password,
                role_title=req.role_title,
                company=req.company,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        token = runtime.orchestrator.store.create_user_session(user["user_id"])
        return {"token": token, "user": user}

    @router.post("/api/auth/login")
    def login_user(req: LoginUserRequest) -> dict[str, Any]:
        user = runtime.orchestrator.store.authenticate_user(email=req.email, password=req.password)
        if not user:
            raise HTTPException(status_code=401, detail="Invalid username/email or password.")
        token = runtime.orchestrator.store.create_user_session(user["user_id"])
        return {"token": token, "user": user}

    @router.get("/api/auth/me")
    def current_user(authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
        token = _extract_bearer_token(authorization)
        user = runtime.orchestrator.store.get_user_by_token(token)
        if not user:
            raise HTTPException(status_code=401, detail="Not signed in.")
        return {"user": user}

    @router.post("/api/auth/logout")
    def logout_user(authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
        token = _extract_bearer_token(authorization)
        ok = runtime.orchestrator.store.delete_user_session(token)
        return {"logged_out": ok}

    return router
