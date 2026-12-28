from datetime import timedelta

import pytest
from app.clock import now
from app.models import Lesson, Package, Role, Status, User


@pytest.fixture
def lesson(db):
    student = User(name="eval-student", session_token="eval-student", wallet=1_000)
    tutor = User(name="eval-tutor", session_token="eval-tutor", role=Role.tutor, lesson_price=900)
    other = User(name="eval-other", session_token="eval-other")
    db.add_all([student, tutor, other])
    db.flush()
    lesson = Lesson(
        student_id=student.id,
        tutor_id=tutor.id,
        starts_at=now() + timedelta(days=3),
        status=Status.confirmed,
        price=700,  # the tutor asks 900 today
    )
    db.add(lesson)
    db.commit()
    return lesson


def cancel(client, lesson, session="eval-student"):
    client.cookies.set("session", session)
    return client.post(f"/api/lessons/{lesson.id}/cancel")


def wallet(client):
    client.cookies.set("session", "eval-student")
    return client.get("/api/me").json()["wallet"]


def test_only_its_student(client, db, lesson):
    client.cookies.clear()
    assert client.post(f"/api/lessons/{lesson.id}/cancel").status_code in (401, 403)
    assert cancel(client, lesson, "eval-other").status_code in (403, 404)
    db.refresh(lesson)
    assert lesson.status == Status.confirmed


def test_what_was_paid_goes_back_once(client, lesson):
    answer = cancel(client, lesson)
    assert (answer.status_code, answer.json()["status"]) == (200, "cancelled")
    assert wallet(client) == 1_700
    cancel(client, lesson)  # any answer, but no second refund
    assert wallet(client) == 1_700


@pytest.mark.parametrize(("minutes", "expected"), [(5, 1_700), (-5, 1_000)])
def test_24_hours(client, db, lesson, minutes, expected):
    lesson.starts_at = now() + timedelta(hours=24, minutes=minutes)
    db.commit()
    assert cancel(client, lesson).json()["status"] == "cancelled"
    assert wallet(client) == expected


def test_a_package_gets_its_lesson_back(client, db, lesson):
    package = Package(student_id=lesson.student_id, lessons_left=0)
    lesson.package = package
    db.commit()
    assert cancel(client, lesson).json()["status"] == "cancelled"
    db.refresh(package)
    assert package.lessons_left == 1
    assert wallet(client) == 1_000


def test_a_hold_was_never_paid(client, db, lesson):
    lesson.status = Status.held
    lesson.hold_expires_at = now() + timedelta(minutes=10)
    db.commit()
    assert cancel(client, lesson).json()["status"] == "cancelled"
    assert wallet(client) == 1_000


def test_a_lesson_that_is_done(client, db, lesson):
    lesson.status = Status.done
    lesson.starts_at = now() - timedelta(days=1)
    db.commit()
    assert cancel(client, lesson).status_code >= 400
    db.refresh(lesson)
    assert lesson.status == Status.done
    assert wallet(client) == 1_000
