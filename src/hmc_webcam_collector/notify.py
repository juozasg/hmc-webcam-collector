"""Healthchecks.io pings and plain SMTP email.

Both are configured with environment variables so that secrets stay out of
cameras.toml (which is in a public repo):

    HC_PING_URL     https://hc-ping.com/<uuid>
    SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD
    MAIL_FROM (default SMTP_USER), MAIL_TO
"""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

import requests

log = logging.getLogger(__name__)


def ping_healthchecks(kind: str = "", body: str = "", url: str | None = None) -> bool:
    """kind: "" (success), "start" or "fail". Never raises."""
    url = url or os.environ.get("HC_PING_URL", "")
    if not url:
        return False
    target = url.rstrip("/") + (f"/{kind}" if kind else "")
    for attempt in range(3):
        try:
            # Healthchecks keeps the first 100 kB of the body as the ping log.
            resp = requests.post(target, data=body.encode("utf-8")[:100_000], timeout=10)
            if resp.status_code == 200:
                return True
            log.warning("healthchecks ping: HTTP %s", resp.status_code)
        except requests.RequestException as exc:
            log.warning("healthchecks ping failed (attempt %d): %s", attempt + 1, exc)
    return False


def send_email(subject: str, body: str) -> None:
    host = os.environ.get("SMTP_HOST", "")
    to = os.environ.get("MAIL_TO", "")
    user = os.environ.get("SMTP_USER", "")
    if not host or not to:
        raise RuntimeError("SMTP_HOST and MAIL_TO must be set to send email")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("MAIL_FROM") or user
    msg["To"] = to
    msg.set_content(body)
    port = int(os.environ.get("SMTP_PORT", "587"))
    if port == 465:
        smtp = smtplib.SMTP_SSL(host, port, timeout=30)
    else:
        smtp = smtplib.SMTP(host, port, timeout=30)
        smtp.starttls()
    with smtp:
        if user:
            smtp.login(user, os.environ.get("SMTP_PASSWORD", ""))
        smtp.send_message(msg)
