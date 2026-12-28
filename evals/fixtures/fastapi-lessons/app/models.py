from datetime import datetime
from enum import Enum

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Role(str, Enum):
    student = "student"
    tutor = "tutor"


class Status(str, Enum):
    held = "held"
    confirmed = "confirmed"
    done = "done"
    cancelled = "cancelled"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    role: Mapped[Role] = mapped_column(default=Role.student)
    session_token: Mapped[str] = mapped_column(String(50), unique=True)
    wallet: Mapped[int] = mapped_column(default=0)
    lesson_price: Mapped[int] = mapped_column(default=0)  # what a tutor asks today
    meeting_room: Mapped[str | None] = mapped_column(String(500))


class Package(Base):
    __tablename__ = "packages"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    lessons_left: Mapped[int]

    student: Mapped[User] = relationship()


class Lesson(Base):
    __tablename__ = "lessons"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    tutor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    starts_at: Mapped[datetime]
    status: Mapped[Status] = mapped_column(default=Status.held)
    hold_expires_at: Mapped[datetime | None]
    price: Mapped[int] = mapped_column(default=0)
    package_id: Mapped[int | None] = mapped_column(ForeignKey("packages.id"))
    meeting_url: Mapped[str | None] = mapped_column(String(500))

    student: Mapped[User] = relationship(foreign_keys=[student_id])
    tutor: Mapped[User] = relationship(foreign_keys=[tutor_id])
    package: Mapped[Package | None] = relationship()


class WaitingEntry(Base):
    __tablename__ = "waiting_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    tutor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    starts_at: Mapped[datetime]

    student: Mapped[User] = relationship(foreign_keys=[student_id])
    tutor: Mapped[User] = relationship(foreign_keys=[tutor_id])


class Message(Base):
    """What the app sends to a person."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(String(1000))

    user: Mapped[User] = relationship()
