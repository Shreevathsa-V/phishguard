# backend/app/oauth_gmail.py
import os
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from app.auth import get_current_user, create_access_token, get_current_user_from_token
from app.models import User
from app.gmail_service import fetch_messages_for_user
from app.email_alert import send_alert  # function that sends via user's creds

router = APIRouter()

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://127.0.0.1:5173")
REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "http://127.0.0.1:8000/auth/google/callback")

if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET):
    print("⚠️ GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET not set in environment variables.")

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]

def _client_config():
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI")

    if not client_id or not client_secret:
        print("❌ Missing Google OAuth credentials from .env")
        raise ValueError("Missing GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET in .env")

    return {
        "web": {
            "client_id": client_id,
            "project_id": "phishguard",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "client_secret": client_secret,
            "redirect_uris": [redirect_uri],
        }
    }

@router.get("/auth/google")
async def initiate_google_auth(current_user=Depends(get_current_user)):
    """Return auth_url for the frontend to redirect the user to."""
    state_token = create_access_token({"sub": current_user.email})
    flow = Flow.from_client_config(
        _client_config(), scopes=SCOPES, redirect_uri=REDIRECT_URI
    )
    auth_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state_token,
    )
    return {"auth_url": auth_url, "state": state}

@router.get("/auth/google/callback")
async def google_auth_callback(request: Request):
    """Exchange code for tokens and save to the corresponding user document."""
    code = request.query_params.get("code")
    state_token = request.query_params.get("state")
    error = request.query_params.get("error")

    if error:
        raise HTTPException(status_code=400, detail=f"Google returned error: {error}")
    if not code or not state_token:
        raise HTTPException(status_code=400, detail="Missing code or state from Google")

    # Validate state token → get user email
    try:
        current_user = await get_current_user_from_token(state_token)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired state token")

    flow = Flow.from_client_config(
        _client_config(), scopes=SCOPES, redirect_uri=REDIRECT_URI, state=state_token
    )

    try:
        flow.fetch_token(code=code)
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Google token exchange failed: {str(e)}")

    credentials = flow.credentials

    db_user = await User.find_one(User.email == current_user.email)
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    db_user.gmail_credentials = {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id or GOOGLE_CLIENT_ID,
        "client_secret": credentials.client_secret or GOOGLE_CLIENT_SECRET,
        "scopes": list(credentials.scopes) if credentials.scopes else SCOPES,
    }
    await db_user.save()

    # Redirect frontend so it can show "connected" state
    return RedirectResponse(url=f"{FRONTEND_URL}?gmail_connected=1")


# ---------- Utility functions used by the app ----------
async def fetch_gmail_emails(user: User, max_messages: int = 20, query: str = "in:inbox newer_than:7d"):
    """
    Fetch messages using the user's saved Gmail credentials.
    Returns the same message structure as gmail_service.fetch_messages_for_user.
    """
    return await fetch_messages_for_user(user, max_messages=max_messages, query=query)


async def send_alert_email(user: User, suspicious_subject: str, sender_address: str, snippet: str, score: float):
    """
    Wrapper that calls email_alert.send_alert (which will send via user's credentials).
    """
    return await send_alert(user, suspicious_subject, sender_address, snippet, score)