"""User and authentication request/response schemas.

Authentication uses email + password with bcrypt hashing.
Tokens are JWT issued after successful password verification.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import ORMModel

__all__ = [
    "UserRegisterRequest",
    "UserLoginRequest",
    "TokenResponse",
    "UserResponse",
    "UserUpdateRequest",
    "UserProgressResponse",
]


class UserRegisterRequest(BaseModel):
    """Request body for registering a new account.

    Role is always set to "student" on the server side — clients cannot
    request teacher or admin roles during public registration. Teacher
    access requires a separate approval workflow managed by admins.
    """

    email: EmailStr
    full_name: Optional[str] = Field(default=None, max_length=255)
    password: str = Field(min_length=8, max_length=128)


class UserLoginRequest(BaseModel):
    """Request body for issuing a token to an existing account."""

    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    """An issued JWT access token."""

    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user_id: int


class UserResponse(ORMModel):
    """A single user account."""

    id: int
    email: str
    full_name: Optional[str]
    role: str
    created_at: datetime


class UserUpdateRequest(BaseModel):
    """Request body for updating a user's profile fields."""

    full_name: Optional[str] = Field(default=None, max_length=255)


class UserProgressResponse(BaseModel):
    """A user's aggregate course/video progress."""

    user_id: int
    course_count: int
    video_count: int
    ready_video_count: int
