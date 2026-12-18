import os
import sqlite3

import rich_click as click

from pigwatch.log import logger
from pigwatch.paths import ROOT

DB = ROOT / "pads.sqlite3"


def max_hours():
    try:
        return float(os.getenv("MAX_HOURS", "24"))
    except ValueError:
        raise click.ClickException("MAX_HOURS must be a number") from None


def connect(path=DB):
    db = sqlite3.connect(path, timeout=10)
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS pads(h INTEGER PRIMARY KEY, n INTEGER, seconds REAL, alert TEXT)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS events(t REAL, house INTEGER, action TEXT, occupants INTEGER, hours REAL)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS telemetry(id INTEGER PRIMARY KEY, fps REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS sightings(id INTEGER PRIMARY KEY,state,house,x,y,seen,updated)")
        db.executemany("INSERT OR IGNORE INTO pads VALUES(?,0,0,'armed')", [(1,), (2,), (3,)])
    return db


def update(db, t, elapsed, actions=(), limit=None, sightings=None, fps=None):
    if limit is None:
        limit = max_hours()
    with db:
        if fps is not None:
            db.execute("INSERT OR REPLACE INTO telemetry VALUES(1,?)", (fps,))
        if sightings is not None:
            db.executemany("INSERT OR REPLACE INTO sightings VALUES(?,?,?,?,?,?,?)", sightings)
        db.execute("UPDATE pads SET seconds=seconds+n*?", (elapsed,))
        for h, action in actions:
            n, seconds = db.execute("SELECT n,seconds FROM pads WHERE h=?", (h,)).fetchone() or (0, 0)
            if action in ("enter", "exit"):
                total = db.execute("SELECT sum(n) FROM pads").fetchone()[0]
                if (action == "enter" and total >= 3) or (action == "exit" and not n):
                    action = "review_" + action
                else:
                    n += 1 if action == "enter" else -1
            elif action == "reset":
                db.execute("UPDATE pads SET seconds=0,alert='armed' WHERE h=?", (h,))
            elif action.startswith("set="):
                n = int(action[4:])
            db.execute("UPDATE pads SET n=? WHERE h=?", (n, h))
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (t, h, action, n, seconds / 3600))
            logger.info("%.3f %s %s %s", t, h, action, n)
        db.execute("UPDATE pads SET alert=CASE WHEN seconds>=? THEN 'due' ELSE 'armed' END", (limit * 3600,))
