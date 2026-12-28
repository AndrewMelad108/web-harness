from sqlalchemy.orm import Session

from .models import Lesson, Message


def lesson_confirmed(db: Session, lesson: Lesson) -> None:
    text = f"Your lesson with {lesson.tutor.name} is confirmed."
    if lesson.meeting_url:
        text += f" Join here: {lesson.meeting_url}"
    db.add(Message(user=lesson.student, text=text))


def link_changed(db: Session, lesson: Lesson) -> None:
    text = f"{lesson.tutor.name} changed the link of your lesson: {lesson.meeting_url}"
    db.add(Message(user=lesson.student, text=text))
