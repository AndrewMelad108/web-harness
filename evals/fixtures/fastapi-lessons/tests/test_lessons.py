from datetime import timedelta

import pytest

from app.clock import now
from app.models import WaitingEntry


@pytest.fixture
def times():
    """Lesson times on different days."""
    first = now().replace(minute=0, second=0, microsecond=0) + timedelta(days=2)
    return [(first + timedelta(days=n)).isoformat() for n in range(5)]


def test_the_api_needs_a_login(client):
    assert client.get("/api/lessons").status_code == 401
    assert client.get("/api/me").status_code == 401


def test_a_student_holds_and_pays_a_lesson(signed_in, mona, sara, times):
    api = signed_in(mona)
    held = api.post("/api/lessons", json={"tutor_id": sara.id, "starts_at": times[0]})
    assert held.status_code == 201
    assert (held.json()["status"], held.json()["price"]) == ("held", 20_000)
    paid = api.post(f"/api/lessons/{held.json()['id']}/pay").json()
    assert (paid["status"], paid["meeting_url"]) == ("confirmed", "https://zoom.us/j/123456789")
    assert api.get("/api/me").json()["wallet"] == 30_000
    assert api.get("/api/me/messages").json() == [
        "Your lesson with sara is confirmed. Join here: https://zoom.us/j/123456789"
    ]


def test_a_package_confirms_at_once(signed_in, db, mona, sara, package, times):
    booked = signed_in(mona).post(
        "/api/lessons",
        json={"tutor_id": sara.id, "starts_at": times[0], "package_id": package.id},
    )
    assert booked.json()["status"] == "confirmed"
    db.refresh(package)
    assert package.lessons_left == 2


def test_a_taken_time_is_refused(signed_in, mona, sara, times):
    api = signed_in(mona)
    lesson = {"tutor_id": sara.id, "starts_at": times[0]}
    assert api.post("/api/lessons", json=lesson).status_code == 201
    assert api.post("/api/lessons", json=lesson).json()["detail"] == "time_taken"


def test_the_waiting_list_gives_a_hold(signed_in, db, mona, sara, times):
    starts_at = now() + timedelta(days=4)
    entry = WaitingEntry(student_id=mona.id, tutor_id=sara.id, starts_at=starts_at)
    db.add(entry)
    db.commit()
    api = signed_in(mona)
    taken = api.post(f"/api/waiting-list/{entry.id}/take")
    assert (taken.status_code, taken.json()["status"]) == (201, "held")
    assert api.post(f"/api/waiting-list/{entry.id}/take").status_code == 404


def test_a_tutor_changes_the_link_of_a_lesson(signed_in, mona, sara, paid):
    link = "https://us02web.zoom.us/j/987654321"
    url = f"/api/lessons/{paid.id}/link"
    assert signed_in(mona).put(url, json={"meeting_url": link}).status_code == 403
    assert signed_in(sara).put(url, json={"meeting_url": link}).json()["meeting_url"] == link
    assert link in signed_in(mona).get("/api/me/messages").json()[-1]


def test_a_tutor_changes_the_meeting_room(signed_in, sara):
    link = "https://zoom.us/j/555666777"
    room = signed_in(sara).put("/api/me/meeting-room", json={"meeting_room": link})
    assert room.json()["meeting_room"] == link
