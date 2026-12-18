"""Small, authenticated interface to the monitor's persistent pad counters."""

import secrets
import sqlite3
import time
from contextlib import closing
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from pigwatch.store import DB, connect, max_hours, update


class House(BaseModel):
    house: int
    hours: float
    occupants: int | None
    pad_due: bool


class Status(BaseModel):
    instance_id: str
    max_hours: float
    camera_online: bool
    visible: int | None
    fps: float | None
    houses: list[House]


def create_app(api_key, database=DB):
    if not api_key or not api_key.strip():
        raise ValueError("API_KEY must be configured")
    limit = max_hours()
    with closing(connect(database)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS server(id INTEGER PRIMARY KEY, instance TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO server VALUES(1,?)", (str(uuid4()),))
        instance = db.execute("SELECT instance FROM server WHERE id=1").fetchone()[0]

    bearer = HTTPBearer(auto_error=False)

    def authenticate(auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if not auth or not secrets.compare_digest(auth.credentials.encode(), api_key.encode()):
            raise HTTPException(401, "Invalid API key", headers={"WWW-Authenticate": "Bearer"})

    app = FastAPI(title="Pigwatch", version="1", dependencies=[Depends(authenticate)])

    @app.get("/api/v1/status")
    def status() -> Status:
        with closing(sqlite3.connect(database)) as db:
            db.execute("BEGIN")
            updated, visible = db.execute("SELECT max(updated),sum(state='visible') FROM sightings").fetchone()
            online = updated is not None and 0 <= time.time() - updated < 15
            fps = db.execute("SELECT fps FROM telemetry WHERE id=1").fetchone()
            houses = [
                House(house=h, hours=seconds / 3600, occupants=count if online else None, pad_due=seconds >= limit * 3600)
                for h, count, seconds in db.execute("SELECT h,n,seconds FROM pads ORDER BY h")
            ]
        return Status(instance_id=instance, max_hours=limit, houses=houses, camera_online=online,
                      visible=visible if online else None, fps=round(fps[0], 2) if online and fps else None)

    @app.post("/api/v1/houses/{house}/reset", status_code=204)
    def reset(house: Annotated[int, Path(ge=1, le=3)], x_pigwatch_instance: Annotated[str | None, Header()] = None) -> None:
        if x_pigwatch_instance is not None and x_pigwatch_instance != instance:
            raise HTTPException(409, "Unexpected Pigwatch server identity")
        with closing(sqlite3.connect(database)) as db:
            update(db, time.time(), 0, [(house, "reset")], limit=limit)

    return app
