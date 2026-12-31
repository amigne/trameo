"""Backup alerts: webhook (JSON POST) and/or email (ADR 0012).

An alert that fails to go out is logged, without failing the backup.
"""

import asyncio
import logging
import smtplib
from dataclasses import dataclass
from typing import Literal

import httpx

from trameo.core.mail import send, smtp_config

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
            out.append("email")
        return out


class Notifier:
    def __init__(self, config: AlertConfig, transport: httpx.AsyncBaseTransport | None = None):
        self.config = config
        self._transport = transport

    async def send(self, title: str, message: str, status: AlertStatus) -> list[str]:
        """Sends the alert on each configured channel; returns those that worked."""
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
            # An address that cannot be read is no `HTTPError` (#985).
            except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
                logger.error("webhook alert failed: %s", exc)
        if self.config.email and self.config.smtp_host:
            try:
                await asyncio.to_thread(self._mail, title, message)
                sent.append("email")
            except (OSError, smtplib.SMTPException) as exc:
                logger.error("email alert failed: %s", exc)
        if not self.config.channels:
            logger.warning("alert without a configured channel: %s — %s", title, message)
        return sent

    def _mail(self, title: str, message: str) -> None:
        config = self.config
        smtp = smtp_config(
            config.smtp_host,
            config.smtp_port,
            config.smtp_user,
            config.smtp_password,
            config.smtp_from,
            config.smtp_security,
        )
        if smtp is None or not config.email:
            return
        send(smtp, config.email, f"[Trameo] {title}", message)
