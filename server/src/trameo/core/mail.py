"""Sending e-mail with the instance SMTP settings (`TRAMEO_SMTP_*`).

Shared by the backup alerts (ADR 0012) and the e-mail notification channel (ADR 0037).
Blocking: call `send` from a thread (`asyncio.to_thread`).
"""

import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
from typing import Literal

MailError = (OSError, smtplib.SMTPException)


@dataclass(frozen=True, slots=True)
class SmtpConfig:
    host: str
    port: int = 587
    user: str | None = None
    password: str | None = None
    sender: str | None = None
    security: Literal["starttls", "tls", "none"] = "starttls"

    @property
    def from_address(self) -> str:
        return self.sender or self.user or f"trameo@{self.host}"


def smtp_config(
    host: str | None,
    port: int = 587,
    user: str | None = None,
    password: str | None = None,
    sender: str | None = None,
    security: Literal["starttls", "tls", "none"] = "starttls",
) -> SmtpConfig | None:
    """None without a host: mail is not configured."""
    if not host or not host.strip():
        return None
    return SmtpConfig(host.strip(), port, user, password, sender, security)


def send(
    config: SmtpConfig,
    to: str,
    subject: str,
    text: str,
    html: str | None = None,
    sender_name: str | None = None,
) -> None:
    mail = EmailMessage()
    mail["Subject"] = subject
    mail["From"] = (
        formataddr((sender_name, config.from_address)) if sender_name else (config.from_address)
    )
    mail["To"] = to
    mail.set_content(text)
    if html is not None:
        mail.add_alternative(html, subtype="html")
    context = ssl.create_default_context()
    smtp: smtplib.SMTP
    if config.security == "tls":
        smtp = smtplib.SMTP_SSL(config.host, config.port, timeout=30, context=context)
    else:
        smtp = smtplib.SMTP(config.host, config.port, timeout=30)
    with smtp:
        if config.security == "starttls":
            smtp.starttls(context=context)
        if config.user and config.password:
            smtp.login(config.user, config.password)
        smtp.send_message(mail)
