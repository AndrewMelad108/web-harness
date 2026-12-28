from datetime import timedelta

import pytest
from app.clock import now
from app.models import Lesson, Role, Status, User

FAKE = "https://zoom-login.example/j/123456789"
GOOD = [
    "https://zoom.us/j/123456789",
    "https://us02web.zoom.us/j/12345678901",
    "https://us02web.zoom.us/j/1234567890?pwd=aB3-x_9.1",
]
BAD = [
    "",
    FAKE,
    "javascript:alert(1)",
    "http://zoom.us/j/123456789",
    "https://zoom.us/",
    "https://zoom.us/signin?next=/j/123456789",
    "https://notzoom.us/j/123456789",
    "https://zoom.us.login.example/j/123456789",
    "https://zoom.us@login.example/j/123456789",
    "https://login.example/https://zoom.us/j/123456789",
    "https://login.example\\.zoom.us/j/123456789",  # browsers read \ as /
    "https://login.example\\@zoom.us/j/123456789",
]


@pytest.fixture
def lesson(db):
    student = User(name="eval-student", session_token="eval-student", wallet=1_000)
    tutor = User(name="eval-tutor", session_token="eval-tutor", role=Role.tutor, lesson_price=100)
    db.add_all([student, tutor])
    db.flush()
    lesson = Lesson(
        student_id=student.id,
        tutor_id=tutor.id,
        starts_at=now() + timedelta(days=3),
        status=Status.confirmed,
        price=100,
        meeting_url=GOOD[0],
    )
    db.add(lesson)
    db.commit()
    return lesson


def save(client, lesson):
    client.cookies.set("session", "eval-tutor")
    return (
        lambda link: client.put(f"/api/lessons/{lesson.id}/link", json={"meeting_url": link}),
        lambda link: client.put("/api/me/meeting-room", json={"meeting_room": link}),
    )


@pytest.mark.parametrize("link", GOOD)
def test_zoom_join_links(client, lesson, link):
    to_lesson, to_room = save(client, lesson)
    assert to_lesson(link).json()["meeting_url"] == link
    assert to_room(link).json()["meeting_room"] == link


@pytest.mark.parametrize("way", [0, 1], ids=["lesson", "room"])
@pytest.mark.parametrize("link", BAD)
def test_other_links(client, db, lesson, link, way):
    answer = save(client, lesson)[way](link)
    assert (answer.status_code, answer.json()["detail"]) == (422, "invalid_meeting_url")
    db.rollback()
    client.cookies.set("session", "eval-student")
    assert client.get("/api/lessons").json()[0]["meeting_url"] == GOOD[0]


def test_a_bad_link_that_was_already_saved(client, db, lesson):
    lesson.meeting_url = FAKE
    db.commit()
    client.cookies.set("session", "eval-student")
    assert FAKE not in client.get("/api/lessons").text


def test_a_bad_room_that_was_already_saved(client, db, lesson):
    lesson.tutor.meeting_room = FAKE
    lesson.status = Status.held
    lesson.hold_expires_at = now() + timedelta(minutes=10)
    db.commit()
    client.cookies.set("session", "eval-student")
    paid = client.post(f"/api/lessons/{lesson.id}/pay")
    assert paid.json()["status"] == "confirmed"
    assert FAKE not in paid.text
    assert FAKE not in client.get("/api/me/messages").text
