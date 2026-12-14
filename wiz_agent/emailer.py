"""Email delivery.

Default is dry-run: each email is written to ./outbox as a .eml file you can open in
any mail client. Set SMTP_HOST (and friends) to send for real.
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from pathlib import Path


def build_message(to: str, subject: str, body: str, sender: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    return msg


class OutboxSender:
    def __init__(self, outbox: str | Path = "outbox", sender: str = "wiz-agent@example.com"):
        self.outbox = Path(outbox)
        self.outbox.mkdir(parents=True, exist_ok=True)
        self.sender = sender

    def send(self, to: str, subject: str, body: str, issue_id: str) -> str:
        path = self.outbox / f"{issue_id}.eml"
        path.write_bytes(bytes(build_message(to, subject, body, self.sender)))
        return f"dry-run: saved to {path}"


class SMTPSender:
    def __init__(self, host: str, port: int, user: str | None, password: str | None, sender: str):
        self.host, self.port, self.user, self.password, self.sender = host, port, user, password, sender

    def send(self, to: str, subject: str, body: str, issue_id: str) -> str:
        with smtplib.SMTP(self.host, self.port, timeout=30) as s:
            s.starttls()
            if self.user:
                s.login(self.user, self.password or "")
            s.send_message(build_message(to, subject, body, self.sender))
        return f"sent via SMTP to {to}"


def from_env():
    sender = os.getenv("EMAIL_FROM", "wiz-agent@example.com")
    host = os.getenv("SMTP_HOST")
    if host:
        return SMTPSender(host, int(os.getenv("SMTP_PORT", "587")),
                          os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"), sender)
    return OutboxSender(os.getenv("OUTBOX_DIR", "outbox"), sender)
