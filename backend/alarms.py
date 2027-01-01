"""Decides when a task rings, sends the notifications, and schedules the next wake-up.

The database is the only source of truth. A wake-up just means "look for due tasks", so a
late, repeated or outdated one is harmless.
"""

import base64
import json
import logging
import time
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import config
from db import Checkpoint, Device, Task

log = logging.getLogger(__name__)

# An unanswered alarm repeats every minute, then every 10 minutes, for about 2 hours in total.
FAST_PUSHES = 10
MAX_PUSHES = 21
FAST_GAP = 60
SLOW_GAP = 600

PUSH_HOSTS = (
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "notify.windows.com",
    "push.apple.com",
)

PUBLIC_KEY = (
    base64.urlsafe_b64encode(
        Vapid.from_string(config.VAPID_PRIVATE_KEY).public_key.public_bytes(
            Encoding.X962, PublicFormat.UncompressedPoint
        )
    )
    .rstrip(b"=")
    .decode()
)


def now() -> int:
    return int(time.time())


def is_push_endpoint(url: str) -> bool:
    """Only known push services, so a made-up endpoint cannot make us call other servers."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and port in (None, 443)
        and any(host == known or host.endswith(f".{known}") for known in PUSH_HOSTS)
    )


def ringing(task: Task, at: int) -> Checkpoint | None:
    """The latest checkpoint that is due and unanswered. It replaces any earlier one."""
    due = [c for c in task.checkpoints if c.due_at <= at and not c.answered]
    return due[-1] if due else None


def next_checkpoint_at(task: Task, at: int) -> int | None:
    return next((c.due_at for c in task.checkpoints if c.due_at > at), None)


def schedule_wake(at: int) -> None:
    """Ask QStash to call /api/wake. Raises if it refuses, so no alarm is lost silently."""
    if not config.ON_VERCEL:
        return
    requests.post(
        f"{config.QSTASH_URL}/v2/publish/{config.PUBLIC_URL}/api/wake",
        headers={
            "Authorization": f"Bearer {config.QSTASH_TOKEN}",
            "Upstash-Not-Before": str(at + 1),
            "Upstash-Forward-Authorization": f"Bearer {config.WAKE_SECRET}",
        },
        timeout=10,
    ).raise_for_status()


def send(db: Session, devices: list[Device], message: dict, topic: str) -> int:
    """Send to each device and return how many accepted. Forgets devices that are gone."""
    sent = 0
    for device in devices:
        endpoint = device.endpoint
        try:
            webpush(
                {"endpoint": endpoint, "keys": {"p256dh": device.p256dh, "auth": device.auth}},
                json.dumps(message),
                vapid_private_key=config.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": config.PUBLIC_URL or "https://example.com"},
                ttl=SLOW_GAP,
                # High urgency wakes a sleeping phone. The topic keeps one pending per task.
                headers={"Urgency": "high", "Topic": topic},
                timeout=10,
            )
            sent += 1
        except WebPushException as error:
            status = error.response.status_code if error.response is not None else None
            if status in (404, 410):
                db.execute(delete(Device).where(Device.endpoint == endpoint))
            else:
                log.warning("Push refused with status %s", status)
        except (requests.RequestException, ValueError) as error:
            log.warning("Push failed: %s", type(error).__name__)
    db.commit()
    return sent


def ring_due_tasks(db: Session) -> None:
    """Notify the owners of every task that is due."""
    at = now()
    tasks = db.scalars(
        select(Task)
        .where(Task.done_at.is_(None), Task.next_push_at <= at)
        .order_by(Task.id)
        .with_for_update()
    ).all()
    messages = []
    for task in tasks:
        upcoming = next_checkpoint_at(task, at)
        task.next_push_at = upcoming
        checkpoint = ringing(task, at)
        if checkpoint is None or checkpoint.pushes >= MAX_PUSHES:
            continue
        checkpoint.pushes += 1
        if checkpoint.pushes < MAX_PUSHES:
            repeat = at + (FAST_GAP if checkpoint.pushes < FAST_PUSHES else SLOW_GAP)
            if upcoming is None or repeat < upcoming:
                # Before the commit: if this fails nothing is saved and QStash tries again.
                schedule_wake(repeat)
                task.next_push_at = repeat
        message = {
            "task_id": task.id,
            "title": task.title,
            "minutes": (at - task.started_at) // 60,
            "final": upcoming is None,
        }
        messages.append((task.email, message))
    db.commit()

    for email, message in messages:
        devices = db.scalars(select(Device).where(Device.email == email)).all()
        send(db, list(devices), message, f"task-{message['task_id']}")
