# backend/app/email_alert.py
from app.gmail_service import send_message_for_user, make_raw_message
from app.models import User

async def send_alert(user: User, suspicious_subject, sender_address, snippet, score):
    """
    Sends a polished HTML phishing alert email via the user's own Gmail account.
    """
    subject = "🚨 PhishGuard Alert: Suspicious Email Detected"

    html_body = f"""
    <html>
      <body style="font-family: 'Inter', Arial, sans-serif; background-color:#f7f8fa; margin:0; padding:0;">
        <div style="max-width:600px; margin:40px auto; background:white; border-radius:10px; overflow:hidden; box-shadow:0 2px 12px rgba(0,0,0,0.08);">
          <div style="background:#d93025; color:white; padding:16px 24px; text-align:center;">
            <h2 style="margin:0;">🚨 Phishing Alert</h2>
          </div>

          <div style="padding:24px;">
            <p>Dear <b>{user.full_name or user.email}</b>,</p>
            <p>PhishGuard detected a potentially <b>phishing email</b> in your Gmail inbox.</p>

            <table style="width:100%; margin:16px 0; border-collapse:collapse;">
              <tr><td style="padding:8px; font-weight:bold;">Subject:</td><td>{suspicious_subject}</td></tr>
              <tr><td style="padding:8px; font-weight:bold;">Sender:</td><td>{sender_address}</td></tr>
              <tr><td style="padding:8px; font-weight:bold;">Risk Score:</td><td><b style="color:#d93025;">{score:.4f}</b></td></tr>
            </table>

            <p style="font-size:14px; color:#555; background:#f8f9fa; padding:12px; border-radius:8px;">
              "{snippet[:250]}..."
            </p>

            <p style="margin-top:20px; color:#555;">
              🚫 Please avoid clicking links or attachments in this email. Report it if unsure.
            </p>

            <div style="margin-top:30px; text-align:center;">
              <a href="https://mail.google.com/" 
                 style="background:#1a73e8; color:white; text-decoration:none; padding:10px 20px; border-radius:6px; font-weight:600;">
                 Open Gmail
              </a>
            </div>
          </div>

          <div style="background:#f1f3f4; padding:12px; text-align:center; color:#777; font-size:12px;">
            🛡️ PhishGuard Pro • Protecting your inbox since 2025
          </div>
        </div>
      </body>
    </html>
    """

    raw = make_raw_message(
        to_email=user.email,
        from_email=user.email,
        subject=subject,
        body=html_body,
        html=True
    )
    return await send_message_for_user(user, raw)