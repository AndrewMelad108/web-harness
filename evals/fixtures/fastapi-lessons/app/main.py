from fastapi import FastAPI

from . import account, lessons

app = FastAPI(title="Lessons")
app.include_router(lessons.router, prefix="/api")
app.include_router(account.router, prefix="/api")
