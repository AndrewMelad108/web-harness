from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Role, User

Db = Annotated[Session, Depends(get_db)]


def get_current_user(request: Request, db: Db) -> User:
    token = request.cookies.get("session")
    user = db.scalar(select(User).where(User.session_token == token)) if token else None
    if user is None:
        raise HTTPException(status_code=401, detail="not_signed_in")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_tutor(user: CurrentUser) -> User:
    if user.role != Role.tutor:
        raise HTTPException(status_code=403, detail="tutors_only")
    return user


CurrentTutor = Annotated[User, Depends(get_current_tutor)]
