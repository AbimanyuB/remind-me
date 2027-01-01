"""Database models and session handling. Every time is a Unix timestamp in seconds."""

from collections.abc import Iterator

from sqlalchemy import BigInteger, ForeignKey, String, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship
from sqlalchemy.pool import NullPool

from config import DATABASE_URL

IS_SQLITE = DATABASE_URL.startswith("sqlite")

if IS_SQLITE:
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
else:
    # Serverless: the provider's pooler owns the connections. Transaction poolers
    # do not support server-side prepared statements.
    engine = create_engine(
        DATABASE_URL, poolclass=NullPool, connect_args={"prepare_threshold": None}
    )


class Base(DeclarativeBase):
    pass


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    title: Mapped[str] = mapped_column(String(120))
    started_at: Mapped[int] = mapped_column(BigInteger)
    done_at: Mapped[int | None] = mapped_column(BigInteger)
    # When the next notification goes out. Null when nothing is left to send.
    next_push_at: Mapped[int | None] = mapped_column(BigInteger, index=True)

    # The last checkpoint is the time limit.
    checkpoints: Mapped[list["Checkpoint"]] = relationship(
        order_by="Checkpoint.due_at", lazy="selectin", cascade="all, delete-orphan"
    )


class Checkpoint(Base):
    __tablename__ = "checkpoints"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    due_at: Mapped[int] = mapped_column(BigInteger)
    answered: Mapped[bool] = mapped_column(default=False)
    pushes: Mapped[int] = mapped_column(default=0)


class Device(Base):
    """A browser that receives notifications."""

    __tablename__ = "devices"

    endpoint: Mapped[str] = mapped_column(String(1000), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))


def init_db() -> None:
    with engine.begin() as connection:
        if not IS_SQLITE:
            # Two cold starts can run this at once; the lock makes them take turns.
            connection.execute(text("SELECT pg_advisory_xact_lock(727266)"))
        Base.metadata.create_all(connection)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
