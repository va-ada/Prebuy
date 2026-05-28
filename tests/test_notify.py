"""Pass 1 tests for ntfy push — httpx mocked; best-effort (never raises)."""
from __future__ import annotations

import httpx

from app.db.models import User
from app.notify.ntfy import notify


def test_notify_posts_and_records_sent(repo, monkeypatch):
    u = repo.create_user(User(name="Rahul"))
    captured = {}

    def fake_post(url, *, content, headers, timeout):
        captured.update(url=url, content=content, headers=headers)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    n = notify(repo, u.id, title="Hello", body="world", kind="classification_complete",
               server="https://ntfy.sh", topic="prebuy-demo-xyz", priority="high",
               tags=["white_check_mark"])
    assert captured["url"] == "https://ntfy.sh/prebuy-demo-xyz"
    assert captured["headers"]["Title"] == "Hello"
    assert captured["headers"]["Priority"] == "high"
    assert captured["headers"]["Tags"] == "white_check_mark"
    assert captured["content"] == b"world"
    assert n.status == "sent"
    assert repo.get_notifications(u.id)[0].status == "sent"


def test_notify_failure_records_failed_without_raising(repo, monkeypatch):
    u = repo.create_user(User(name="Rahul"))

    def boom(*args, **kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr(httpx, "post", boom)
    n = notify(repo, u.id, title="t", body="b", kind="x",
               server="https://ntfy.sh", topic="prebuy-demo-xyz")
    assert n.status == "failed"  # retried then swallowed — never propagated


def test_notify_no_topic_is_queued_no_network(repo, monkeypatch):
    u = repo.create_user(User(name="Rahul"))
    calls = {"n": 0}

    def fake_post(*args, **kwargs):
        calls["n"] += 1
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "post", fake_post)
    n = notify(repo, u.id, title="t", body="b", kind="x", server="https://ntfy.sh", topic="")
    assert n.status == "queued"
    assert calls["n"] == 0  # no network call when topic is unconfigured
