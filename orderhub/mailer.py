"""Transactional e-mail. Plain SMTP, templates in orderhub/templates."""

import logging
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from string import Template

log = logging.getLogger(__name__)

SMTP_HOST = os.environ.get("SMTP_HOST", "localhost")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "1025"))
MAIL_FROM = os.environ.get("MAIL_FROM", "orders@parcelry.example")
TEMPLATES = Path(__file__).parent / "templates"


def render(name: str, **context) -> str:
    return Template((TEMPLATES / name).read_text()).safe_substitute(**context)


def send(to: str, subject: str, body: str) -> bool:
    message = EmailMessage()
    message["From"] = MAIL_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
            smtp.send_message(message)
    except OSError:
        log.exception("could not send mail to %s", to)
        return False
    return True


def send_order_confirmation(order, merchant) -> bool:
    body = render(
        "order_confirmed.txt",
        order_number=order.order_number,
        merchant_name=merchant.name,
        total=f"{order.total_cents / 100:.2f} {order.currency}",
    )
    return send(merchant.contact_email, f"Order {order.order_number} confirmed", body)
