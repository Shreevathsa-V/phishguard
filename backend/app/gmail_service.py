# backend/app/gmail_service.py
import os
import base64
from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from app.models import User
from typing import List, Dict
from email.mime.text import MIMEText
from google.auth.exceptions import RefreshError
from fastapi import HTTPException

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]

async def get_user_creds(user: User) -> Credentials:
    info = user.gmail_credentials
    if not info:
        raise FileNotFoundError("User has not connected Gmail account")
    creds = Credentials(
        token=info.get("token"),
        refresh_token=info.get("refresh_token"),
        token_uri=info.get("token_uri"),
        client_id=info.get("client_id"),
        client_secret=info.get("client_secret"),
        scopes=info.get("scopes", SCOPES),
    )

    try:
        # refresh if expired
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            user.gmail_credentials = {
                "token": creds.token,
                "refresh_token": creds.refresh_token,
                "token_uri": creds.token_uri,
                "client_id": creds.client_id,
                "client_secret": creds.client_secret,
                "scopes": creds.scopes,
            }
            await user.save()

    except RefreshError:
        # revoke stored credentials and prompt re-auth
        user.gmail_credentials = None
        await user.save()
        raise HTTPException(
            status_code=401,
            detail="Gmail access expired or revoked. Please reconnect your account.",
        )

    return creds

async def build_gmail_service_for_user(user: User):
    creds = await get_user_creds(user)
    service = build("gmail", "v1", credentials=creds)
    return service

async def fetch_messages_for_user(user: User, max_messages=20, query="in:inbox newer_than:7d") -> List[Dict]:
    svc = await build_gmail_service_for_user(user)
    resp = svc.users().messages().list(userId="me", q=query, maxResults=max_messages).execute()
    messages = resp.get("messages", [])
    out = []
    for m in messages:
        mid = m["id"]
        msg = svc.users().messages().get(userId="me", id=mid, format="full").execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        subject = headers.get("Subject", "(no subject)")
        sender = headers.get("From", "(unknown)")
        snippet = msg.get("snippet", "")
        # Extract body (prefer text/plain parts)
        body = ""
        payload = msg.get("payload", {})
        def extract_text_from_payload(p):
            if not p:
                return ""
            if p.get("mimeType") == "text/plain" and p.get("body", {}).get("data"):
                return p["body"]["data"]
            if "parts" in p:
                for part in p["parts"]:
                    txt = extract_text_from_payload(part)
                    if txt:
                        return txt
            return ""
        raw_body = extract_text_from_payload(payload)
        if raw_body:
            import base64
            try:
                body = base64.urlsafe_b64decode(raw_body + "==").decode("utf-8", errors="ignore")
            except Exception:
                body = ""
        out.append({"id": mid, "subject": subject, "from": sender, "snippet": snippet, "body": body})
    return out

async def send_message_for_user(user: User, raw_message):
    """
    Send email using Gmail API and user's stored credentials.
    """
    creds = await get_user_creds(user)
    service = build("gmail", "v1", credentials=creds)
    try:
        sent = (
            service.users()
            .messages()
            .send(userId="me", body=raw_message)
            .execute()
        )
        print(f"✅ Alert sent to {user.email}, messageId={sent.get('id')}")
        return sent
    except Exception as e:
        print(f"⚠️ Failed to send alert email for {user.email}: {e}")
        raise

def make_raw_message(to_email, from_email, subject, body, html=False):
    from email.mime.text import MIMEText
    msg = MIMEText(body, "html" if html else "plain")
    msg["to"] = to_email
    msg["from"] = from_email
    msg["subject"] = subject
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return {"raw": raw}