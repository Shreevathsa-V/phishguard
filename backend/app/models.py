# backend/app/models.py
from __future__ import annotations

from datetime import datetime
from typing import Optional

from beanie import Document
from pydantic import BaseModel, EmailStr, Field


class User(Document):
    email: str
    username: Optional[str] = None
    full_name: Optional[str] = None
    hashed_password: Optional[str] = None
    gmail_credentials: Optional[dict] = None
    created_at: datetime = datetime.utcnow()

    class Settings:
        name = "users"

    class Config:
        schema_extra = {
            "example": {
                "username": "vathsa",
                "email": "vathsa@example.com",
                "full_name": "Shreevathsa V",
            }
        }

class UserCreate(BaseModel):
    email: EmailStr
    password: str
    full_name: Optional[str] = None
    username: Optional[str] = None

class Email(Document):
    user_id: str
    subject: str
    sender: str
    snippet: str
    score: float = 0.0
    label: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "emails"
