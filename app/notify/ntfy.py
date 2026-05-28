"""Best-effort ntfy.sh push notifications.

Never raises into the calling flow — a failed push is logged and recorded with
status='failed', but classification / ranking continue regardless. Every attempt
writes a `notifications` row so the history is auditable. If the topic isn't
configured, we no-op (status='queued') instead of calling the network.
"""
from __future__ import annotations

from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.db.models import Notification
from app.db.repo import Repo
from app.logging_setup import get_logger

logger = get_logger(__name__)

# Topic values that mean "not really configured".
_PLACEHOLDER_TOPICS = {"", "changeme", "your-topic-here", "prebuy-topic"}


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception_type(httpx.HTTPError),
)
def _post(url: str, *, title: str, body: str, priority: str, tags: list[str]) -> int:
    resp = httpx.post(
        url,
        content=body.encode("utf-8"),
        headers={"Title": title, "Priority": priority, "Tags": ",".join(tags)},
        timeout=5.0,
    )
    resp.raise_for_status()
    return resp.status_code


def notify(
    repo: Repo,
    user_id: int,
    *,
    title: str,
    body: str,
    kind: str,
    server: str,
    topic: str,
    priority: str = "default",
    tags: list[str] | None = None,
) -> Notification:
    """Send a push (best-effort) and record it. Returns the persisted Notification.
    NEVER raises — callers can fire-and-forget."""
    tags = tags or []
    payload: dict[str, Any] = {
        "title": title, "body": body, "priority": priority, "tags": tags, "kind": kind,
    }

    if not topic or topic.strip().lower() in _PLACEHOLDER_TOPICS:
        logger.info("ntfy_skipped_not_configured", extra={"kind": kind})
        return repo.add_notification(
            Notification(user_id=user_id, kind=kind, payload=payload, status="queued")
        )

    url = f"{server.rstrip('/')}/{topic}"
    try:
        code = _post(url, title=title, body=body, priority=priority, tags=tags)
        logger.info("ntfy_sent", extra={"kind": kind, "http_status": code})
        status = "sent"
    except Exception as exc:  # noqa: BLE001 - best-effort; must never break the flow
        logger.warning("ntfy_send_failed", extra={"kind": kind, "error": type(exc).__name__})
        status = "failed"
    return repo.add_notification(
        Notification(user_id=user_id, kind=kind, payload=payload, status=status)
    )
