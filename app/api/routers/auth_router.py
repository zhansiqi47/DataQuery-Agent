import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from app.clients.mysql_client_manager import meta_mysql_client_manager
from app.core.auth import (
    TOKEN_TTL_SECONDS,
    USERNAME_PATTERN,
    hash_password,
    token_digest,
    verify_password,
)

auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)
dummy_hash = hash_password(secrets.token_urlsafe(32)) #防御“时序攻击（Timing Attack）”和“用户名枚举攻击”的核心手段

class LoginRequest(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    password: SecretStr

class PublicUser(BaseModel):
    id: str
    username: str

def unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )

@auth_router.post("/login")
async def login(body: LoginRequest, response: Response):
    password = body.password.get_secret_value()
    if not 12<=len(password)<128:
        raise unauthorized("用户名或密码错误")

    async with meta_mysql_client_manager.session_factory() as db:
        result = await db.execute(
            text(
                """
                SELECT id, password_hash
                FROM app_user
                WHERE username = :username
                """
            ),
            {"username": body.username},
        )
        user = result.mappings().one_or_none()

    Stored_hash = user["password_hash"] if user else dummy_hash
    password_ok = await run_in_threadpool(verify_password, password, Stored_hash)
    if user is None or not password_ok:
        raise unauthorized("用户名或密码错误")

    token = secrets.token_urlsafe(32)
    async with meta_mysql_client_manager.session_factory() as db:
        async with db.begin():
            await db.execute(
                text(
                    """
                    INSERT INTO auth_session (token_hash, user_id, expires_at)
                    VALUES (:token_hash, :user_id, TIMESTAMPADD(SECOND, :ttl, UTC_TIMESTAMP()))
                    """
                ),
                {
                    "token_hash": token_digest(token),
                    "user_id": user["id"],
                    "ttl": TOKEN_TTL_SECONDS,
                },
            )
    response.headers["Cache-Control"] = "no-store"
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": TOKEN_TTL_SECONDS,
    }

async def get_current_user(
        credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer)
    ],) -> PublicUser:
    if credentials is None or len(credentials.credentials) != 43:
        raise unauthorized("请先登录")
    async with meta_mysql_client_manager.session_factory() as db:
        result = await db.execute(
            text(
                """
                SELECT u.id, u.username
                FROM auth_session As s
                JOIN app_user AS u ON u.id = s.user_id
                WHERE s.token_hash = :token_hash
                  AND s.expires_at > UTC_TIMESTAMP()
                """
            ),
            {"token_hash": token_digest(credentials.credentials)},
        )
        user = result.mappings().one_or_none()
    if user is None:
        raise unauthorized("登陆已失效，请先登录")
    return PublicUser(id=user["id"], username=user["username"])

CurrentUser = Annotated[PublicUser, Depends(get_current_user)]

@auth_router.get("/me", response_model=PublicUser)
async def get_me(current_user: CurrentUser):
    return current_user