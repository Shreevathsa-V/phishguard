import os
from typing import Sequence, Type
from motor.motor_asyncio import AsyncIOMotorClient
from beanie import init_beanie, Document

MONGODB_URI = os.getenv("MONGODB_URI")
DB_NAME = os.getenv("DB_NAME")

_client: AsyncIOMotorClient | None = None

async def init_db():
    """
    Initialize Mongo client and Beanie with document models.
    """
    global _client
    if not MONGODB_URI:
        raise ValueError("❌ MONGODB_URI not set in environment variables.")
    if not DB_NAME:
        raise ValueError("❌ DB_NAME not set in environment variables.")

    print(f"📦 Connecting to MongoDB cluster...")
    _client = AsyncIOMotorClient(MONGODB_URI)
    db = _client[DB_NAME]  # ✅ Explicitly select DB name

    from app.models import User, Email  # Import here to avoid circular deps
    docs: Sequence[Type[Document]] = [User, Email]

    await init_beanie(database=db, document_models=docs)
    print(f"✅ MongoDB connected to database '{DB_NAME}' successfully.")