"""Database tables. Kept in PostgreSQL. The tests can also use SQLite.

All `*_t` columns are seconds on the match clock: video time for a video file,
seconds since recording started for a live camera.
"""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Double, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Camera(Base):
    __tablename__ = "cameras"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    position: Mapped[str] = mapped_column(String(50), default="front")
    kind: Mapped[str] = mapped_column(String(10))  # usb, network, file
    source: Mapped[str] = mapped_column(String(1000))
    calibration: Mapped[dict | None] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Video files only: the times at which the referee pressed Go.
    go_marks: Mapped[list] = mapped_column(JSON, default=list)


# Relations load with "selectin": few round trips, because the database can be online.
class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    left_name: Mapped[str] = mapped_column(String(100))
    right_name: Mapped[str] = mapped_column(String(100))
    arm: Mapped[str] = mapped_column(String(5))  # left, right
    table_name: Mapped[str] = mapped_column(String(50), default="")
    scoreboard_id: Mapped[str] = mapped_column(String(100), default="")
    state: Mapped[str] = mapped_column(String(10), default="idle")
    mode: Mapped[str] = mapped_column(String(5))  # live, file
    camera_ids: Mapped[list] = mapped_column(JSON)  # main camera first
    auto_go_t: Mapped[float | None] = mapped_column(Double)
    go_t: Mapped[float | None] = mapped_column(Double)  # latest Go
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    winner: Mapped[str | None] = mapped_column(String(5))  # left, right
    reason: Mapped[str | None] = mapped_column(String(20))
    webhook_status: Mapped[str] = mapped_column(String(20), default="off")

    events: Mapped[list["Event"]] = relationship(lazy="selectin", order_by="Event.t", cascade="all, delete-orphan")
    recordings: Mapped[list["Recording"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class Recording(Base):
    __tablename__ = "recordings"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"))
    path: Mapped[str] = mapped_column(String(1000))
    start_t: Mapped[float] = mapped_column(Double, default=0.0)
    status: Mapped[str] = mapped_column(String(10))  # recording, ready, failed
    dropped_frames: Mapped[int] = mapped_column(Integer, default=0)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))
    side: Mapped[str | None] = mapped_column(String(5))
    t: Mapped[float] = mapped_column(Double)
    source: Mapped[str] = mapped_column(String(10))  # referee, missed, detector
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id"))
    confidence: Mapped[float | None] = mapped_column(Double)
    visibility: Mapped[float | None] = mapped_column(Double)
    model_version: Mapped[str | None] = mapped_column(String(50))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    clips: Mapped[list["Clip"]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    reviews: Mapped[list["Review"]] = relationship(lazy="selectin", order_by="Review.id", cascade="all, delete-orphan")


class Clip(Base):
    __tablename__ = "clips"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"))
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending, ready, failed
    path: Mapped[str] = mapped_column(String(1000), default="")
    start_t: Mapped[float] = mapped_column(Double, default=0.0)
    duration: Mapped[float] = mapped_column(Double, default=0.0)


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    reviewer: Mapped[str] = mapped_column(String(100), default="")
    verdict: Mapped[str] = mapped_column(String(10))  # correct, wrong, unclear
    corrected_type: Mapped[str | None] = mapped_column(String(30))
    corrected_side: Mapped[str | None] = mapped_column(String(5))
    corrected_t: Mapped[float | None] = mapped_column(Double)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Dataset(Base):
    """Used from the training phase onwards."""
    __tablename__ = "datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(50), unique=True)
    clips: Mapped[list] = mapped_column(JSON, default=list)
    split: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Model(Base):
    """Used from the training phase onwards."""
    __tablename__ = "models"
    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(50), unique=True)
    dataset_id: Mapped[int | None] = mapped_column(ForeignKey("datasets.id"))
    scores: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="candidate")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
