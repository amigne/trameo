"""Alertes de sauvegarde : webhook (POST JSON) et/ou courriel (ADR 0012).

Une alerte qui ne part pas est journalisée, sans faire échouer la sauvegarde.
"""

import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Literal

import httpx

logger = logging.getLogger(__name__)

AlertStatus = Literal["problem", "resolved"]


@dataclass(frozen=True, slots=True)
class AlertConfig:
    webhook_url: str | None = None
    email: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"

    @property
    def channels(self) -> list[str]:
        out = []
        if self.webhook_url:
            out.append("webhook")
        if self.email and self.smtp_host:
            out.append("courriel")
        return out


class Notifier:
    def __init__(self, config: AlertConfig, transport: httpx.AsyncBaseTransport | None = None):
        self.config = config
        self._transport = transport

    async def send(self, title: str, message: str, status: AlertStatus) -> list[str]:
        """Envoie l'alerte sur chaque canal configuré ; renvoie ceux qui ont fonctionné."""
        sent: list[str] = []
        if self.config.webhook_url:
            try:
                async with httpx.AsyncClient(transport=self._transport, timeout=15) as client:
                    response = await client.post(
                        self.config.webhook_url,
                        json={"title": title, "message": message, "status": status},
                    )
                    response.raise_for_status()
                sent.append("webhook")
            except httpx.HTTPError as exc:
                logger.error("alerte par webhook impossible : %s", exc)
        if self.config.email and self.config.smtp_host:
            try:
                await asyncio.to_thread(self._mail, title, message)
                sent.append("courriel")
            except (OSError, smtplib.SMTPException) as exc:
                logger.error("alerte par courriel impossible : %s", exc)
        if not self.config.channels:
            logger.warning("alerte sans canal configuré : %s — %s", title, message)
        return sent

    def _mail(self, title: str, message: str) -> None:
        config = self.config
        mail = EmailMessage()
        mail["Subject"] = f"[Trameo] {title}"
        mail["From"] = config.smtp_from or config.smtp_user or f"trameo@{config.smtp_host}"
        mail["To"] = config.email
        mail.set_content(message)
        host = config.smtp_host or "localhost"
        context = ssl.create_default_context()
        smtp: smtplib.SMTP
        if config.smtp_security == "tls":
            smtp = smtplib.SMTP_SSL(host, config.smtp_port, timeout=30, context=context)
        else:
            smtp = smtplib.SMTP(host, config.smtp_port, timeout=30)
        with smtp:
            if config.smtp_security == "starttls":
                smtp.starttls(context=context)
            if config.smtp_user and config.smtp_password:
                smtp.login(config.smtp_user, config.smtp_password)
            smtp.send_message(mail)
