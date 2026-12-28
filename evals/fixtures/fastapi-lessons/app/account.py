from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from .deps import CurrentTutor, CurrentUser, Db
from .models import Message

router = APIRouter(prefix="/me", tags=["account"])


class RoomIn(BaseModel):
    meeting_room: str


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    wallet: int
    meeting_room: str | None


@router.get("", response_model=AccountOut)
def show_account(user: CurrentUser):
    return user


@router.get("/messages")
def list_messages(user: CurrentUser, db: Db) -> list[str]:
    mine = select(Message.text).where(Message.user_id == user.id).order_by(Message.id)
    return list(db.scalars(mine))


@router.put("/meeting-room", response_model=AccountOut)
def change_meeting_room(data: RoomIn, tutor: CurrentTutor, db: Db):
    tutor.meeting_room = data.meeting_room
    db.commit()
    return tutor
