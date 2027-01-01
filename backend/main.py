"""Remind Me API. Every route except sign-in and the wake-up requires an allowlisted session."""

import asyncio
import hmac
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import requests
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import alarms
import auth
import config
from db import Checkpoint, Device, Task, engine, get_session, init_db

log = logging.getLogger(__name__)

DB = Annotated[Session, Depends(get_session)]
# QStash's free plan delays a message by at most 7 days; 5 leaves room.
Minutes = Annotated[int, Field(ge=1, le=5 * 24 * 60)]


def _push_endpoint(url: str) -> str:
    if not alarms.is_push_endpoint(url):
        raise ValueError("unknown push service")
    return url


Endpoint = Annotated[str, Field(max_length=1000), AfterValidator(_push_endpoint)]


class TaskIn(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    checks: Annotated[list[Minutes], Field(max_length=10)]
    limit: Minutes

    @model_validator(mode="after")
    def checks_come_before_limit(self):
        if any(check >= self.limit for check in self.checks):
            raise ValueError("checks must come before the limit")
        return self


class ExtendIn(BaseModel):
    minutes: Minutes


class CheckpointOut(BaseModel):
    due_at: int
    answered: bool


class TaskOut(BaseModel):
    id: int
    title: str
    started_at: int
    checkpoints: list[CheckpointOut]


class TaskList(BaseModel):
    now: int  # lets the browser correct a wrong clock
    tasks: list[TaskOut]


class DeviceKeys(BaseModel):
    p256dh: Annotated[str, Field(min_length=1, max_length=200)]
    auth: Annotated[str, Field(min_length=1, max_length=100)]


class EndpointIn(BaseModel):
    endpoint: Endpoint


class DeviceIn(EndpointIn):
    keys: DeviceKeys


def _ring() -> None:
    with Session(engine) as db:
        alarms.ring_due_tasks(db)


async def _local_scheduler() -> None:
    while True:
        try:
            await asyncio.to_thread(_ring)
        except Exception:
            log.exception("Ringing failed, trying again")
        await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    scheduler = None if config.ON_VERCEL else asyncio.create_task(_local_scheduler())
    yield
    if scheduler:
        scheduler.cancel()


app = FastAPI(
    title="Remind Me API",
    lifespan=lifespan,
    docs_url="/api/docs",
    # Without the schema the docs page is off too; it is only needed locally.
    openapi_url=None if config.ON_VERCEL else "/api/openapi.json",
)
api = APIRouter(prefix="/api")


@app.exception_handler(requests.RequestException)
def on_scheduler_error(_request: Request, error: requests.RequestException) -> JSONResponse:
    log.error("Scheduler call failed: %s", type(error).__name__)
    return JSONResponse({"detail": "Alarm gagal dijadwalkan. Coba lagi."}, 503)


def open_task(db: Session, task_id: int, email: str) -> Task:
    """Locked, so an answer and a wake-up cannot overwrite each other."""
    task = db.scalar(
        select(Task)
        .where(Task.id == task_id, Task.email == email, Task.done_at.is_(None))
        .with_for_update()
    )
    if task is None:
        raise HTTPException(404, "Tugas ini sudah selesai atau tidak ada.")
    return task


def answer_due(task: Task, at: int) -> None:
    for checkpoint in task.checkpoints:
        if checkpoint.due_at <= at:
            checkpoint.answered = True


@api.get("/tasks")
def list_tasks(db: DB, user: auth.CurrentUser) -> TaskList:
    tasks = db.scalars(
        select(Task).where(Task.email == user.email, Task.done_at.is_(None)).order_by(Task.id)
    )
    return TaskList.model_validate(
        {"now": alarms.now(), "tasks": list(tasks)}, from_attributes=True
    )


@api.post("/tasks", status_code=201)
def create_task(body: TaskIn, db: DB, user: auth.CurrentUser) -> dict[str, int]:
    at = alarms.now()
    times = [at + minutes * 60 for minutes in sorted({*body.checks, body.limit})]
    task = Task(
        email=user.email,
        title=body.title,
        started_at=at,
        next_push_at=times[0],
        checkpoints=[Checkpoint(due_at=due) for due in times],
    )
    db.add(task)
    db.flush()
    # Every checkpoint gets its wake-up now, so answering one never has to schedule the next.
    for due in times:
        alarms.schedule_wake(due)
    db.commit()
    return {"id": task.id}


@api.post("/tasks/{task_id}/waiting", status_code=204)
def still_waiting(task_id: int, db: DB, user: auth.CurrentUser) -> None:
    """Silence the alarm until the next checkpoint."""
    task = open_task(db, task_id, user.email)
    at = alarms.now()
    upcoming = alarms.next_checkpoint_at(task, at)
    if upcoming is None:
        # Silencing the last alarm would let the task be forgotten.
        raise HTTPException(409, "Batas waktu sudah habis. Pilih selesai atau tambah waktu.")
    answer_due(task, at)
    task.next_push_at = upcoming
    db.commit()


@api.post("/tasks/{task_id}/extend", status_code=204)
def extend(task_id: int, body: ExtendIn, db: DB, user: auth.CurrentUser) -> None:
    """Silence the alarm and ring again after the given minutes."""
    task = open_task(db, task_id, user.email)
    at = alarms.now()
    due = at + body.minutes * 60
    upcoming = alarms.next_checkpoint_at(task, at)
    answer_due(task, at)
    task.next_push_at = due if upcoming is None else min(due, upcoming)
    task.checkpoints.append(Checkpoint(due_at=due))
    alarms.schedule_wake(due)
    db.commit()


@api.post("/tasks/{task_id}/done", status_code=204)
def finish(task_id: int, db: DB, user: auth.CurrentUser) -> None:
    task = open_task(db, task_id, user.email)
    task.done_at = alarms.now()
    task.next_push_at = None
    db.commit()


@api.get("/push-key")
def push_key(_user: auth.CurrentUser) -> dict[str, str]:
    return {"key": alarms.PUBLIC_KEY}


@api.put("/devices", status_code=204)
def save_device(body: DeviceIn, db: DB, user: auth.CurrentUser) -> None:
    db.merge(Device(endpoint=body.endpoint, email=user.email, **body.keys.model_dump()))
    db.commit()


@api.post("/devices/remove", status_code=204)
def remove_device(body: EndpointIn, db: DB, user: auth.CurrentUser) -> None:
    db.execute(delete(Device).where(Device.endpoint == body.endpoint, Device.email == user.email))
    db.commit()


@api.post("/devices/test", status_code=204)
def test_device(body: EndpointIn, db: DB, user: auth.CurrentUser) -> None:
    device = db.get(Device, body.endpoint)
    if device is None or device.email != user.email:
        raise HTTPException(404, "Perangkat ini belum terdaftar.")
    if not alarms.send(db, [device], {"test": True}, "test"):
        raise HTTPException(502, "Notifikasi tes gagal dikirim. Coba lagi sebentar.")


@api.post("/wake", status_code=204)
def wake(db: DB, authorization: Annotated[str, Header()] = "") -> None:
    expected = f"Bearer {config.WAKE_SECRET}"
    if not hmac.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "Tidak diizinkan.")
    alarms.ring_due_tasks(db)


app.include_router(auth.router)
app.include_router(api)
