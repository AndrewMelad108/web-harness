"""Booking a lesson. The callers commit."""

from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from . import messages
from .clock import now
from .models import Lesson, Package, Role, Status, User, WaitingEntry

HOLD = timedelta(minutes=15)


def is_taken(db: Session, tutor: User, starts_at: datetime) -> bool:
    active = or_(
        Lesson.status.in_([Status.confirmed, Status.done]),
        and_(Lesson.status == Status.held, Lesson.hold_expires_at > now()),
    )
    lesson = select(Lesson.id).where(
        Lesson.tutor_id == tutor.id, Lesson.starts_at == starts_at, active
    )
    return db.scalar(lesson.limit(1)) is not None


def new_lesson(db: Session, student: User, tutor_id: int, starts_at: datetime) -> Lesson:
    tutor = db.get(User, tutor_id)
    if tutor is None or tutor.role != Role.tutor:
        raise HTTPException(status_code=404, detail="tutor_not_found")
    if starts_at <= now():
        raise HTTPException(status_code=422, detail="in_the_past")
    if is_taken(db, tutor, starts_at):
        raise HTTPException(status_code=409, detail="time_taken")
    lesson = Lesson(student=student, tutor=tutor, starts_at=starts_at, price=tutor.lesson_price)
    db.add(lesson)
    return lesson


def confirm(db: Session, lesson: Lesson) -> None:
    lesson.status = Status.confirmed
    lesson.hold_expires_at = None
    lesson.meeting_url = lesson.tutor.meeting_room
    messages.lesson_confirmed(db, lesson)


def hold(db: Session, student: User, tutor_id: int, starts_at: datetime) -> Lesson:
    lesson = new_lesson(db, student, tutor_id, starts_at)
    lesson.hold_expires_at = now() + HOLD
    return lesson


def book_with_package(
    db: Session, student: User, tutor_id: int, starts_at: datetime, package_id: int
) -> Lesson:
    package = db.get(Package, package_id)
    if package is None or package.student_id != student.id:
        raise HTTPException(status_code=404, detail="package_not_found")
    if package.lessons_left < 1:
        raise HTTPException(status_code=409, detail="package_is_used_up")
    lesson = new_lesson(db, student, tutor_id, starts_at)
    lesson.package = package
    package.lessons_left -= 1
    confirm(db, lesson)
    return lesson


def take_from_waiting_list(db: Session, student: User, entry: WaitingEntry) -> Lesson:
    lesson = Lesson(
        student=student,
        tutor=entry.tutor,
        starts_at=entry.starts_at,
        price=entry.tutor.lesson_price,
        hold_expires_at=now() + HOLD,
    )
    if is_taken(db, entry.tutor, entry.starts_at):
        raise HTTPException(status_code=409, detail="time_taken")
    db.add(lesson)
    db.delete(entry)
    return lesson


def pay(db: Session, lesson: Lesson) -> None:
    if lesson.status != Status.held or lesson.hold_expires_at <= now():
        raise HTTPException(status_code=409, detail="hold_ran_out")
    if lesson.student.wallet < lesson.price:
        raise HTTPException(status_code=402, detail="wallet_too_low")
    lesson.student.wallet -= lesson.price
    confirm(db, lesson)
