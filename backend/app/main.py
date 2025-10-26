# backend/app/main.py
import os
from pathlib import Path
from datetime import datetime
from fastapi import FastAPI, Depends, HTTPException, Request, Query, Body
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from beanie import init_beanie
from app.ml_utils import ensure_model_files
from app.models import User, Email
from app.auth import get_current_user
from app.db import init_db
from app.auth import register_user, authenticate_user, create_token_for_user
from app.schemas import UserCreate, LoginRequest, TokenResponse

# wrappers from oauth_gmail
from app.oauth_gmail import router as oauth_router, fetch_gmail_emails, send_alert_email

from app.ml_utils import predict_texts, load_model, load_tokenizer

# load .env
env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=env_path)
print("✅ GOOGLE_CLIENT_ID:", os.getenv("GOOGLE_CLIENT_ID"))

MONGO_URI = os.getenv("MONGODB_URI")
DB_NAME = os.getenv("DB_NAME", os.getenv("MONGODB_DB", "phishguard"))

# init_db moved to app.db; but keep sanity check
async def _init_db_local():
    if not MONGO_URI:
        raise ValueError("❌ MONGODB_URI not set in environment variables.")
    client = AsyncIOMotorClient(MONGO_URI)
    await init_beanie(database=client[DB_NAME], document_models=[User, Email])
    print(f"✅ MongoDB connected to database '{DB_NAME}' successfully.")

MODEL_PATH = os.getenv("MODEL_PATH", "saved/model.keras")
TOKENIZER_PATH = os.getenv("TOKENIZER_PATH", "saved/tokenizer.json")
MAX_LEN = int(os.getenv("MAX_LEN", "200"))
ALERT_THRESHOLD = float(os.getenv("ALERT_THRESHOLD", "0.8"))

app = FastAPI(title="PhishGuard Pro", version="2.1")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def on_startup():
    ensure_model_files()
    await _init_db_local()
    app.state.model = load_model(MODEL_PATH)
    app.state.tokenizer = load_tokenizer(TOKENIZER_PATH)
    print("✅ Model and tokenizer loaded successfully.")

app.include_router(oauth_router)

# --- AUTH endpoints omitted (keep your existing ones) ---
@app.post("/auth/register", response_model=dict)
async def api_register(req: UserCreate):
    user = await register_user(req)
    return {"email": user.email, "id": str(user.id)}

@app.post("/auth/login", response_model=TokenResponse)
async def api_login(req: LoginRequest):
    user = await authenticate_user(req.email, req.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_token_for_user(user)
    return {"access_token": token, "token_type": "bearer"}

@app.get("/auth/me")
async def api_me(current_user=Depends(get_current_user)):
    return {
        "id": str(current_user.id),
        "email": current_user.email,
        "username": current_user.username,
        "full_name": current_user.full_name,
        "gmail_connected": bool(current_user.gmail_credentials),
    }

# PREDICT
@app.post("/predict")
async def predict_email(payload: dict, request: Request, current_user=Depends(get_current_user)):
    model = getattr(request.app.state, "model", None)
    tokenizer = getattr(request.app.state, "tokenizer", None)
    if not model or not tokenizer:
        raise HTTPException(status_code=503, detail="ML model not loaded.")
    text = payload.get("text", "")
    if not text.strip():
        raise HTTPException(status_code=400, detail="Empty text")
    preds = predict_texts(model, tokenizer, [text], max_len=MAX_LEN)
    score = float(preds[0])
    label = int(score >= 0.5)
    return {"score": score, "label": label}

# EMAIL SCAN (multi-user, send alerts using each user's Gmail creds)
@app.post("/emails/scan")
async def scan_gmail_emails(payload: dict = Body(...), current_user: User = Depends(get_current_user)):
    max_messages = int(payload.get("max_messages", 20))
    query = payload.get("query", "in:inbox newer_than:7d")

    msgs = await fetch_gmail_emails(current_user, max_messages=max_messages, query=query)
    if not msgs:
        return {"scanned": 0, "phishing_detected": 0, "emails": []}

    model = app.state.model
    tokenizer = app.state.tokenizer

    results = []
    phishing_count = 0

    for m in msgs:
        body = m.get("body", "") or m.get("snippet", "") or ""
        preds = predict_texts(model, tokenizer, [body], max_len=MAX_LEN)
        score = float(preds[0])
        label = int(score >= 0.5)

        email_doc = Email(
            user_id=str(current_user.id),
            subject=m.get("subject", "(No subject)"),
            sender=m.get("from", "Unknown sender"),
            snippet=m.get("snippet", ""),
            score=score,
            label=label,
        )
        results.append(email_doc)

        # send alert using the *user's* own Gmail creds if above threshold
        if label == 1:
            phishing_count += 1

            # Always count correctly, even if alert fails
            if score >= ALERT_THRESHOLD:
                try:
                    await send_alert_email(
                        current_user,
                        m.get("subject", "(No subject)"),
                        m.get("from", ""),
                        m.get("snippet", ""),
                        score,
                    )
                except Exception as e:
                    print(f"⚠️ Failed to send alert email: {e}")

    if results:
        await Email.insert_many(results)

    return {
        "scanned": len(msgs),
        "phishing_detected": phishing_count,
        "emails": [r.dict() for r in results],
    }

# STATS & LATEST (keep as you already have)
@app.get("/emails/stats")
async def get_email_stats(current_user: User = Depends(get_current_user)):
    phishing = await Email.find({"user_id": str(current_user.id), "label": 1}).to_list()
    legit = await Email.find({"user_id": str(current_user.id), "label": 0}).to_list()
    return {"total_scanned": len(phishing) + len(legit), "total_phishing": len(phishing)}

@app.get("/emails/latest")
async def get_latest_emails(current_user: User = Depends(get_current_user), limit: int = Query(20)):
    emails = await Email.find({"user_id": str(current_user.id)}).sort("-created_at").limit(limit).to_list()
    return [e.dict() for e in emails]

@app.get("/health")
async def health():
    return {"status": "ok"}