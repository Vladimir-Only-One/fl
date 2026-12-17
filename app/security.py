import hashlib
import hmac
import secrets
from datetime import timedelta
from email.message import EmailMessage
import smtplib
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from app import config
from app.db import now
from app.models import LoginSession

hasher = PasswordHasher()
def digest(value):
    return hmac.new(config.SESSION_SECRET.encode(), value.encode(), hashlib.sha256).hexdigest()

def verify_password(hash_value, password):
    try:
        return hasher.verify(hash_value, password)
    except (VerificationError, InvalidHashError):
        return False

def create_session(db, user_id):
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=digest(token), user_id=user_id, expires_at=now()+timedelta(seconds=config.SESSION_SECONDS)))
    db.commit()
    return token

def csrf_token(token):
    return digest("csrf:" + token)

def send_reset(email, token):
    if not config.SMTP_HOST:
        raise RuntimeError("SMTP не настроен")
    msg = EmailMessage()
    msg["From"] = config.SMTP_FROM
    msg["To"] = email
    msg["Subject"] = "Восстановление пароля Заказы FL"
    msg.set_content(f"Ссылка действует 30 минут.\n{config.PUBLIC_URL}/reset?token={token}")
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as smtp:
        smtp.starttls()
        if config.SMTP_USER:
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(msg)
