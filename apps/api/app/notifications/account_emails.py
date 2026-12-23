"""E-mails with set-up, reset and confirmation links (ADR-0080; FR-ACC-018).

Accounts belong to no school, so these do not go through a school's outbox. The link's row in
``auth.links`` is the queue: :func:`send_pending` (Celery ``notifications.send_account_emails``,
every 10 seconds) claims queued links, makes each token again from its row and the sign-in secret,
and sends one e-mail through the configured provider. So no token and no address is ever in a
task argument or on the broker. At most once per attempt; a provider that was unreachable is asked
again with a growing wait, an unknown outcome is not (audit YM-06); the person can always ask for a
new link. English (ADR-0036). Log lines: template key, link id, codes.
"""

from __future__ import annotations

from typing import Any, Final

from celery import shared_task

from app.core.config import get_settings
from app.core.logging import get_logger
from app.identity import account_links
from app.notifications import email

log = get_logger(__name__)

TEMPLATES: Final = {
    "setup": "account.setup_link",
    "reset": "account.reset_link",
    "verify_email": "account.confirm_email",
    "email_changed": "account.email_changed",
}
BATCH: Final = 50


def _send(sender: email.EmailSender, link: account_links.LinkToSend) -> None:
    key = TEMPLATES[link.purpose]
    params = (
        {"sign_in_url": get_settings().app_origin}
        if link.purpose == "email_changed"
        else {"link": link.url, "valid_for": _duration(link.valid_minutes)}
    )
    content = email.render_email(key, params, "en")
    try:
        sender.send(
            email.EmailMessage(
                to=link.to,
                subject=content.subject,
                text=content.text,
                template_key=key,
                language=content.language,
            )
        )
    except (email.EmailRejected, email.EmailOutcomeUnknown) as exc:
        account_links.finished(link.id, sent=False)
        log.error(
            "notifications.account_email.given_up",
            action=key,
            resource_id=link.id,
            error_code=exc.code,
        )
    except email.EmailUnavailable as exc:
        again = account_links.try_again(link)
        log.warning(
            "notifications.account_email.unavailable",
            action=key,
            resource_id=link.id,
            error_code=exc.code,
            outcome="retry" if again else "given_up",
        )
    else:
        account_links.finished(link.id, sent=True)
        log.info("notifications.account_email.sent", action=key, resource_id=link.id)


def _duration(minutes: int) -> str:
    if minutes < 120:
        return f"{minutes} minutes"
    return f"{minutes // 60} hours"


def send_pending(limit: int = BATCH) -> int:
    """Send what is queued; returns how many links were taken."""
    sender = email.get_sender(get_settings())
    if sender is None:
        return 0
    taken = 0
    # One link at a time (FR-DDA-462): a taken link is ``sending`` and never taken again, so a
    # run that dies may strand only the one in flight, not every link it had listed.
    while taken < limit and (links := account_links.claim(1)):
        _send(sender, links[0])
        taken += 1
    return taken


@shared_task(name="notifications.send_account_emails", acks_late=True, ignore_result=True)
def send_account_emails() -> int:
    return send_pending()


def beat_schedule() -> dict[str, dict[str, Any]]:
    return {
        "notifications-send-account-emails": {
            "task": "notifications.send_account_emails",
            "schedule": 10.0,
        }
    }


__all__ = ["TEMPLATES", "beat_schedule", "send_pending"]
