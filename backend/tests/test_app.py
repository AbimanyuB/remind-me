import types

import pytest
import requests
from pywebpush import WebPushException

import alarms
import config

PHONE = "https://fcm.googleapis.com/fcm/send/phone"


def device(endpoint=PHONE):
    return {"endpoint": endpoint, "keys": {"p256dh": "key", "auth": "auth"}}


def refuse(_at):
    raise requests.ConnectionError


@pytest.fixture
def phone(world):
    assert world.client.put("/api/devices", json=device()).status_code == 204
    return world


def create(world, checks=(5, 30), limit=120):
    body = {"title": "Input DB", "checks": list(checks), "limit": limit}
    response = world.client.post("/api/tasks", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def act(world, task_id, action, **body):
    return world.client.post(f"/api/tasks/{task_id}/{action}", json=body or None).status_code


def tasks(world):
    return world.client.get("/api/tasks").json()["tasks"]


def test_rings_at_each_checkpoint_then_at_the_limit(phone):
    start = phone.time
    task = create(phone)
    assert phone.wakes == [start + 300, start + 1800, start + 7200]

    assert phone.wait(4.9) == []
    assert phone.wait(0.1) == [{"task_id": task, "title": "Input DB", "minutes": 5, "final": False}]
    assert act(phone, task, "waiting") == 204
    assert phone.wait(20) == []

    [second] = phone.wait(5)
    assert (second["minutes"], second["final"]) == (30, False)
    assert act(phone, task, "waiting") == 204

    [last] = phone.wait(90)
    assert (last["minutes"], last["final"]) == (120, True)


def test_repeats_every_15_minutes_until_answered(phone):
    task = create(phone)
    assert len(phone.wait(5)) == 1
    assert phone.wakes[-1] == phone.time + 900
    assert phone.wait(14) == []
    assert len(phone.wait(1)) == 1
    act(phone, task, "waiting")
    assert phone.wait(9) == []


def test_repeated_wake_does_not_notify_twice(phone):
    create(phone)
    assert len(phone.wait(5)) == 1
    assert phone.wait(0) == []


def test_unanswered_alarm_stops_after_2_hours_but_stays_listed(phone):
    create(phone, checks=[], limit=5)
    phone.wait(5)
    for _ in range(200):
        phone.wait(1)
    assert len(phone.sent) == alarms.MAX_PUSHES
    assert len(tasks(phone)) == 1


def test_a_later_checkpoint_replaces_an_ignored_one(phone):
    task = create(phone, checks=[5, 6], limit=60)
    phone.wait(5)
    assert len(phone.wait(1)) == 1
    act(phone, task, "waiting")
    assert [c["answered"] for c in tasks(phone)[0]["checkpoints"]] == [True, True, False]


def test_ignored_checkpoint_does_not_swallow_the_next(phone):
    create(phone, checks=[5], limit=200)
    phone.wait(5)
    for _ in range(194):
        phone.wait(1)
    [last] = phone.wait(1)
    assert last["final"] is True


def test_limit_cannot_be_silenced_only_finished_or_extended(phone):
    task = create(phone, checks=[], limit=5)
    phone.wait(5)
    assert act(phone, task, "waiting") == 409
    assert act(phone, task, "extend", minutes=15) == 204
    assert phone.wakes[-1] == phone.time + 900
    assert phone.wait(14) == []
    assert phone.wait(1)[0]["final"] is True


def test_finishing_cancels_everything(phone):
    task = create(phone)
    phone.wait(5)
    assert act(phone, task, "done") == 204
    assert phone.wait(500) == []
    assert tasks(phone) == []
    assert act(phone, task, "done") == 404


def test_users_cannot_see_or_touch_each_other(phone):
    task = create(phone)
    phone.login("two@example.com")
    assert tasks(phone) == []
    for action in ("waiting", "done"):
        assert act(phone, task, action) == 404
    assert act(phone, task, "extend", minutes=5) == 404
    phone.client.post("/api/devices/remove", json={"endpoint": PHONE})
    assert phone.client.post("/api/devices/test", json={"endpoint": PHONE}).status_code == 404
    assert len(phone.wait(5)) == 1


def test_gone_device_is_forgotten_and_others_still_ring(phone, monkeypatch):
    laptop = "https://updates.push.services.mozilla.com/laptop"
    phone.client.put("/api/devices", json=device(laptop))
    calls = []

    def webpush(subscription, _data, **_options):
        calls.append(subscription["endpoint"])
        if subscription["endpoint"] == PHONE:
            raise WebPushException("gone", response=types.SimpleNamespace(status_code=410))

    monkeypatch.setattr(alarms, "webpush", webpush)
    create(phone)
    phone.wait(5)
    phone.wait(15)
    assert sorted(calls) == sorted([PHONE, laptop, laptop])


def test_task_is_not_saved_when_scheduling_fails(world, monkeypatch):
    monkeypatch.setattr(alarms, "schedule_wake", refuse)
    body = {"title": "x", "checks": [], "limit": 5}
    assert world.client.post("/api/tasks", json=body).status_code == 503
    assert tasks(world) == []


def test_failed_repeat_schedule_is_retried(phone, monkeypatch):
    create(phone)
    phone.time += 300
    working = alarms.schedule_wake
    monkeypatch.setattr(alarms, "schedule_wake", refuse)
    headers = {"Authorization": f"Bearer {config.WAKE_SECRET}"}
    assert phone.client.post("/api/wake", headers=headers).status_code == 503
    assert phone.sent == []
    monkeypatch.setattr(alarms, "schedule_wake", working)
    assert len(phone.wait(0)) == 1


def test_qstash_request(monkeypatch):
    calls = []

    def post(url, headers, timeout):
        calls.append((url, headers))
        return types.SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr(alarms.requests, "post", post)
    monkeypatch.setattr(config, "ON_VERCEL", True)
    monkeypatch.setattr(config, "QSTASH_URL", "https://qstash.example")
    monkeypatch.setattr(config, "QSTASH_TOKEN", "token")
    monkeypatch.setattr(config, "PUBLIC_URL", "https://app.example")
    alarms.schedule_wake(1000)
    [(url, headers)] = calls
    assert url == "https://qstash.example/v2/publish/https://app.example/api/wake"
    assert headers["Upstash-Not-Before"] == "1001"
    assert headers["Upstash-Forward-Authorization"] == f"Bearer {config.WAKE_SECRET}"


@pytest.mark.parametrize(
    "body",
    [
        {"title": "  ", "checks": [], "limit": 5},
        {"title": "x", "checks": [5], "limit": 5},
        {"title": "x", "checks": [0], "limit": 5},
        {"title": "x", "checks": [], "limit": 99999},
    ],
)
def test_invalid_task(world, body):
    assert world.client.post("/api/tasks", json=body).status_code == 422


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/x",
        "https://localhost/x",
        "https://fcm.googleapis.com.example.com/x",
        "https://fcm.googleapis.com@169.254.169.254/x",
        "https://fcm.googleapis.com:8080/x",
    ],
)
def test_unknown_push_service_is_refused(world, endpoint):
    assert world.client.put("/api/devices", json=device(endpoint)).status_code == 422


def test_sign_in_is_required(world):
    world.client.cookies.clear()
    assert world.client.get("/api/tasks").status_code == 401
    assert world.client.post("/api/tasks", json={}).status_code == 401
    assert world.client.post("/api/wake").status_code == 401
    world.login("stranger@example.com")
    assert world.client.get("/api/tasks").status_code == 401
