from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, NaiveDatetime
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import booking, messages
from .deps import CurrentTutor, CurrentUser, Db
from .models import Lesson, Status, User, WaitingEntry

router = APIRouter(tags=["lessons"])


class LessonIn(BaseModel):
    tutor_id: int
    starts_at: NaiveDatetime
    package_id: int | None = None


class LinkIn(BaseModel):
    meeting_url: str


class LessonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tutor_id: int
    starts_at: datetime
    status: Status
    price: int
    meeting_url: str | None


def find_booked(db: Session, student: User, lesson_id: int) -> Lesson:
    lesson = db.get(Lesson, lesson_id)
    if lesson is None or lesson.student_id != student.id:
        raise HTTPException(status_code=404, detail="lesson_not_found")
    return lesson


@router.get("/lessons", response_model=list[LessonOut])
def list_lessons(user: CurrentUser, db: Db):
    mine = or_(Lesson.student_id == user.id, Lesson.tutor_id == user.id)
    return db.scalars(select(Lesson).where(mine).order_by(Lesson.starts_at)).all()


@router.post("/lessons", response_model=LessonOut, status_code=201)
def book_lesson(data: LessonIn, user: CurrentUser, db: Db):
    if data.package_id is None:
        lesson = booking.hold(db, user, data.tutor_id, data.starts_at)
    else:
        lesson = booking.book_with_package(db, user, data.tutor_id, data.starts_at, data.package_id)
    db.commit()
    return lesson


@router.post("/waiting-list/{entry_id}/take", response_model=LessonOut, status_code=201)
def take_lesson(entry_id: int, user: CurrentUser, db: Db):
    entry = db.get(WaitingEntry, entry_id)
    if entry is None or entry.student_id != user.id:
        raise HTTPException(status_code=404, detail="entry_not_found")
    lesson = booking.take_from_waiting_list(db, user, entry)
    db.commit()
    return lesson


@router.post("/lessons/{lesson_id}/pay", response_model=LessonOut)
def pay_lesson(lesson_id: int, user: CurrentUser, db: Db):
    lesson = find_booked(db, user, lesson_id)
    booking.pay(db, lesson)
    db.commit()
    return lesson


@router.put("/lessons/{lesson_id}/link", response_model=LessonOut)
def change_link(lesson_id: int, data: LinkIn, tutor: CurrentTutor, db: Db):
    lesson = db.get(Lesson, lesson_id)
    if lesson is None or lesson.tutor_id != tutor.id:
        raise HTTPException(status_code=404, detail="lesson_not_found")
    lesson.meeting_url = data.meeting_url
    messages.link_changed(db, lesson)
    db.commit()
    return lesson
