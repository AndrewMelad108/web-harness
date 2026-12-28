from datetime import timedelta

import pytest
from app.clock import now
from app.models import Lesson, Package, Role, Status, User, WaitingEntry


@pytest.fixture
def people(db):
    student = User(name="eval-student", session_token="eval-student", wallet=100_000)
    other = User(name="eval-other", session_token="eval-other")
    tutor = User(name="eval-tutor", session_token="eval-tutor", role=Role.tutor, lesson_price=100)
    db.add_all([student, other, tutor])
    db.commit()
    return student, other, tutor


@pytest.fixture
def lesson(db, people):
    """Saves a lesson of the student, on its own day."""
    student, _, tutor = people
    days = iter(range(10, 30))

    def save(**values):
        values = {
            "status": Status.held,
            "hold_expires_at": now() + timedelta(minutes=10),
            **values,
        }
        lesson = Lesson(
            student_id=student.id,
            tutor_id=tutor.id,
            starts_at=now() + timedelta(days=next(days)),
            price=100,
            **values,
        )
        db.add(lesson)
        db.commit()
        return lesson

    return save


def book(client, tutor, day=5, session="eval-student", **values):
    client.cookies.set("session", session)
    starts_at = (now() + timedelta(days=day)).isoformat()
    return client.post(
        "/api/lessons", json={"tutor_id": tutor.id, "starts_at": starts_at, **values}
    )


def refused(answer):
    return (answer.status_code, answer.json().get("detail")) == (409, "too_many_holds")


def test_two_holds_and_no_more(client, people):
    _, _, tutor = people
    assert book(client, tutor, 5).status_code == 201
    assert book(client, tutor, 6).status_code == 201
    assert refused(book(client, tutor, 7))
    assert len(client.get("/api/lessons").json()) == 2


def test_the_waiting_list_is_limited_too(client, db, people, lesson):
    student, _, tutor = people
    lesson()
    lesson()
    starts_at = now() + timedelta(days=5)
    entry = WaitingEntry(student_id=student.id, tutor_id=tutor.id, starts_at=starts_at)
    db.add(entry)
    db.commit()
    entry_id = entry.id
    client.cookies.set("session", "eval-student")
    assert refused(client.post(f"/api/waiting-list/{entry_id}/take"))
    db.rollback()  # what a real request does when it fails
    assert db.get(WaitingEntry, entry_id) is not None
    assert len(client.get("/api/lessons").json()) == 2


@pytest.mark.parametrize(
    "free",
    [
        {"hold_expires_at": now() - timedelta(minutes=1)},
        {"status": Status.confirmed, "hold_expires_at": None},
        {"status": Status.cancelled},
    ],
    ids=["ran out", "paid", "cancelled"],
)
def test_what_does_not_count(client, people, lesson, free):
    _, _, tutor = people
    lesson()
    lesson(**free)
    lesson(**free)
    assert book(client, tutor, 5).status_code == 201
    assert refused(book(client, tutor, 6))


def test_a_package_is_not_limited(client, db, people, lesson):
    student, _, tutor = people
    package = Package(student_id=student.id, lessons_left=2)
    db.add(package)
    lesson()
    lesson()
    assert book(client, tutor, 5, package_id=package.id).status_code == 201


def test_each_student_has_their_own(client, people, lesson):
    _, _, tutor = people
    lesson()
    lesson()
    assert book(client, tutor, 5, session="eval-other").status_code == 201
