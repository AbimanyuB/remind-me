import json
import os
import tempfile
from pathlib import Path

os.environ["GOOGLE_CLIENT_ID"] = "test-client"
os.environ["ALLOWED_EMAILS"] = "One@example.com, two@example.com"
os.environ["SESSION_SECRET"] = "x" * 40
# A throwaway key that only signs messages to fake devices.
os.environ["VAPID_PRIVATE_KEY"] = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE"
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or (
    f"sqlite:///{(Path(tempfile.mkdtemp()) / 'test.db').as_posix()}"
)

import pytest
from fastapi.testclient import TestClient

import alarms
import auth
import config
import main
from db import Base, engine

WAKE = {"Authorization": f"Bearer {config.WAKE_SECRET}"}


class World:
    """A clock the test moves, plus everything the app sent out."""

    def __init__(self, client: TestClient):
        self.client = client
        self.time = 1_800_000_000
        self.wakes: list[int] = []
        self.sent: list[dict] = []

    def login(self, email: str) -> None:
        session = auth.serializer.dumps({"email": email, "name": email})
        self.client.cookies.set(auth.COOKIE, session)

    def wait(self, minutes: float) -> list[dict]:
        """Move the clock, wake the app once, and return the new notifications."""
        self.time += round(minutes * 60)
        before = len(self.sent)
        assert self.client.post("/api/wake", headers=WAKE).status_code == 204
        return self.sent[before:]


@pytest.fixture
def world(monkeypatch):
    Base.metadata.drop_all(engine)

    async def no_scheduler():
        pass

    monkeypatch.setattr(main, "_local_scheduler", no_scheduler)
    with TestClient(main.app) as client:
        world = World(client)
        monkeypatch.setattr(alarms, "now", lambda: world.time)
        monkeypatch.setattr(alarms, "schedule_wake", world.wakes.append)
        monkeypatch.setattr(
            alarms, "webpush", lambda _device, data, **_: world.sent.append(json.loads(data))
        )
        world.login("one@example.com")
        yield world
