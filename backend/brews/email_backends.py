"""HTTPS email backends for hosts that block outbound SMTP ports (e.g. Render free tier)."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from collections.abc import Iterable
from email.utils import parseaddr
from typing import Any

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.message import EmailMessage, EmailMultiAlternatives

logger = logging.getLogger(__name__)

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"


class BrevoApiEmailBackend(BaseEmailBackend):
    """Send transactional emails via Brevo's HTTPS REST API (port 443)."""

    def send_messages(self, email_messages: Iterable[EmailMessage]) -> int:
        messages = list(email_messages)
        if not messages:
            return 0

        api_key = (getattr(settings, "BREWTIPO_BREVO_API_KEY", "") or "").strip()
        if not api_key:
            if not self.fail_silently:
                raise RuntimeError("BREWTIPO_BREVO_API_KEY is not configured.")
            return 0

        timeout = int(getattr(settings, "EMAIL_TIMEOUT", 10) or 10)
        sent = 0
        for message in messages:
            if self._send_one(message, api_key=api_key, timeout=timeout):
                sent += 1
        return sent

    def _send_one(self, message: EmailMessage, *, api_key: str, timeout: int) -> bool:
        from_raw = message.from_email or getattr(settings, "DEFAULT_FROM_EMAIL", "")
        sender_name, sender_addr = parseaddr(from_raw)
        if not sender_addr:
            if not self.fail_silently:
                raise ValueError(f"Invalid sender email address: {from_raw!r}")
            return False

        recipients = []
        for raw_to in message.to:
            name, addr = parseaddr(raw_to)
            if addr:
                entry: dict[str, str] = {"email": addr}
                if name:
                    entry["name"] = name
                recipients.append(entry)
        if not recipients:
            return False

        sender: dict[str, str] = {"email": sender_addr}
        if sender_name:
            sender["name"] = sender_name

        payload: dict[str, Any] = {
            "sender": sender,
            "to": recipients,
            "subject": message.subject,
            "textContent": str(message.body or ""),
        }

        if isinstance(message, EmailMultiAlternatives):
            for alt_content, mimetype in message.alternatives:
                if mimetype == "text/html":
                    payload["htmlContent"] = str(alt_content)
                    break

        req = urllib.request.Request(
            BREVO_API_URL,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "api-key": api_key,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status >= 300:
                    raise RuntimeError(f"Brevo API returned HTTP {resp.status}")
            return True
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:400]
            logger.error("Brevo API send failed: HTTP %s %s", exc.code, body)
            if not self.fail_silently:
                raise RuntimeError(f"Brevo API error ({exc.code}): {body}") from exc
            return False
        except Exception as exc:
            logger.exception("Brevo API send error")
            if not self.fail_silently:
                raise RuntimeError("Failed to send email via Brevo API.") from exc
            return False
