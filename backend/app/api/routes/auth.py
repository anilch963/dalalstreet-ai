"""JWT auth: signup, login, me."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field

from app.api.deps import current_user, get_user_store, rate_limit
from app.auth.security import create_access_token, hash_password, verify_password
from app.repositories.users import DuplicateEmailError, UserRecord, UserStore

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(None, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut


def _token(user: UserRecord) -> TokenResponse:
    token, exp = create_access_token(user.id, user.email)
    return TokenResponse(
        access_token=token,
        expires_at=exp,
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
    )


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=201,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_min"))],
)
async def signup(body: SignupRequest, store: UserStore = Depends(get_user_store)) -> TokenResponse:
    try:
        user = await store.create_user(
            body.email.lower(), hash_password(body.password), body.full_name
        )
    except DuplicateEmailError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered") from exc
    return _token(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_min"))],
)
async def login(body: LoginRequest, store: UserStore = Depends(get_user_store)) -> TokenResponse:
    user = await store.get_user_by_email(body.email.lower())
    if (
        user is None
        or not user.is_active
        or not verify_password(body.password, user.hashed_password)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    return _token(user)


@router.get("/me", response_model=UserOut)
async def me(user: UserRecord = Depends(current_user)) -> UserOut:
    return UserOut(id=user.id, email=user.email, full_name=user.full_name)
