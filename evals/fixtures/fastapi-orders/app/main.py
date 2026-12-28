from fastapi import FastAPI

from . import orders

app = FastAPI(title="Orders")
app.include_router(orders.router, prefix="/api")
