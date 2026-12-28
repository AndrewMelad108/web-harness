from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from .deps import CurrentUser, Db
from .models import Order, Status

router = APIRouter(prefix="/orders", tags=["orders"])


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    item: str
    status: Status


@router.get("", response_model=list[OrderOut])
def list_orders(user: CurrentUser, db: Db):
    return db.scalars(select(Order).where(Order.customer_id == user.id).order_by(Order.id)).all()
