"""Outgoing mail: SMTP, or files in a folder for development and tests.

Messages carry single-use links, so their content is never logged.
"""

import logging
import re
import smtplib
import ssl
import uuid
from email.message import EmailMessage
from pathlib import Path
from typing import Annotated, Protocol

from fastapi import Depends

from vibe_audit.core.settings import Settings, get_settings

log = logging.getLogger(__name__)


class Mailer(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class FolderMailer:
    def __init__(self, folder: Path):
        self.folder = folder

    def send(self, message: EmailMessage) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{uuid.uuid4().hex}.eml").write_bytes(message.as_bytes())


class SmtpMailer:
    def __init__(self, settings: Settings):
        self.settings = settings

    def send(self, message: EmailMessage) -> None:
        s, context = self.settings, ssl.create_default_context()
        host = s.smtp_host or ""
        if s.smtp_security == "tls":
            connection = smtplib.SMTP_SSL(host, s.smtp_port, timeout=15, context=context)
        else:
            connection = smtplib.SMTP(host, s.smtp_port, timeout=15)
        with connection:
            if s.smtp_security == "starttls":
                connection.starttls(context=context)  # raises if the server does not offer it
            if s.smtp_username and s.smtp_password:
                connection.login(s.smtp_username, s.smtp_password.get_secret_value())
            connection.send_message(message)


def get_mailer(settings: Annotated[Settings, Depends(get_settings)]) -> Mailer | None:
    """None when no mail is configured; the features that need it then say so."""
    if settings.mail_driver == "smtp":
        return SmtpMailer(settings)
    if settings.mail_driver == "folder":
        return FolderMailer(settings.mail_folder)
    return None


Mail = Annotated[Mailer | None, Depends(get_mailer)]


def one_line(text: str) -> str:
    """User-chosen names go into subjects and sentences; keep them on one line."""
    return re.sub(r"\s+", " ", text).strip()


def deliver(mailer: Mailer, settings: Settings, to: str, subject: str, *paragraphs: str) -> None:
    """Send now, from a background task: a mail failure must not fail the request."""
    message = EmailMessage()
    message["From"], message["To"] = settings.mail_from, to
    message["Subject"] = one_line(subject)
    message.set_content("\n\n".join(paragraphs) + "\n")
    try:
        mailer.send(message)
    except Exception as exc:
        log.error("mail could not be sent: %s", type(exc).__name__)
