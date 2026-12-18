import json
import os
import shlex
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

import cv2
import rich_click as click

from pigwatch.coats import load_profiles
from pigwatch.lastseen import LastSeen
from pigwatch.log import configure_logging, logger
from pigwatch.paths import CONFIG, IMAGES, ROOT, VIDEOS

DB = ROOT / "pads.sqlite3"


def load_settings(path):
    if not path.is_file():
        return
    for number, line in enumerate(path.read_text().splitlines(), 1):
        key, sep, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        if not sep or key not in {"RTSP_URL", "HA_URL", "HA_TOKEN", "MAX_HOURS"} or key in os.environ:
            continue
        try:
            fields = shlex.split(value, comments=True)
        except ValueError:
            raise click.ClickException(f"Invalid quoting in {path} line {number}") from None
        if len(fields) > 1:
            raise click.ClickException(f"Quote the value of {key} in {path} line {number}")
        if fields:
            os.environ[key] = fields[0]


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
        db.execute("CREATE TABLE IF NOT EXISTS sightings(id INTEGER PRIMARY KEY,state,house,x,y,seen,updated)")
        db.executemany("INSERT OR IGNORE INTO pads VALUES(?,0,0,'armed')", [(1,), (2,), (3,)])
    return db


def update(db, t, elapsed, actions=(), limit=None, sightings=None):
    if limit is None:
        limit = max_hours()
    with db:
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
        db.execute("UPDATE pads SET alert='pending' WHERE seconds>=? AND alert='armed'", (limit * 3600,))


def notify(h, hours):
    url = os.environ["HA_URL"].rstrip("/") + "/api/services/persistent_notification/create"
    title = f"Guinea pigs · House {h}" if h else "Pigwatch test"
    message = f"Change the pad in house {h}. Usage is {hours:.2f} pig-hours." if h else "Connection successful."
    data = dict(title=title, message=message, notification_id=f"pigwatch_{h}")
    headers = {"Authorization": "Bearer " + os.environ["HA_TOKEN"], "Content-Type": "application/json"}
    with urlopen(Request(url, json.dumps(data).encode(), headers), timeout=5) as response:
        response.read()


def deliver(db):
    for h, seconds in db.execute("SELECT h,seconds FROM pads WHERE alert='pending'").fetchall():
        try:
            notify(h, seconds / 3600)
        except Exception as error:
            logger.error("HA delivery failed for H%s (%s)", h, type(error).__name__)
        else:
            with db:
                db.execute("UPDATE pads SET alert='sent' WHERE h=? AND alert='pending'", (h,))


def worker():
    db = connect()
    while True:
        deliver(db)
        time.sleep(15)


def camera():
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
    params = [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 8000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 6000]
    return cv2.VideoCapture(os.environ["RTSP_URL"], cv2.CAP_FFMPEG, params)


def counts_now(db):
    return [n for (n,) in db.execute("SELECT n FROM pads ORDER BY h")]


def monitor(specs):
    import fcntl

    lock = open(ROOT / "watch.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    db = connect()
    with db:
        db.execute("DELETE FROM sightings")
    Thread(target=worker, daemon=True).start()
    while True:
        cap = camera()
        last = previous = None
        while True:
            ok, frame = cap.read()
            if not ok:
                logger.warning("Stream unavailable, retrying in 5 s")
                break
            now, t = time.monotonic(), time.time()
            if previous is None or now - previous > 2:
                vision = LastSeen(specs, counts_now(db))
                update(db, t, 0, [(0, "start_or_gap")])
                last = now
            previous = now
            _, events = vision.process(frame, now)
            if events or now - last >= 1:
                rows = vision.rows(now, t)
                update(db, t, now - last, events, sightings=rows)
                if counts_now(db) != vision.tracker.counts():
                    vision.restart(counts_now(db))
                last = now
        cap.release()
        time.sleep(5)


def replay(specs, filename, counts):
    from pigwatch.houses import detect, library

    cap = cv2.VideoCapture(filename)
    if not cap.isOpened():
        raise click.ClickException("Cannot read clip")
    fps = cap.get(cv2.CAP_PROP_FPS) or 15
    VIDEOS.mkdir(parents=True, exist_ok=True)
    output = cv2.VideoWriter(str(VIDEOS / "review.avi"), cv2.VideoWriter_fourcc(*"MJPG"), fps, (640, 360))
    if not output.isOpened():
        raise click.ClickException("Cannot write review.avi")
    vision = None
    db = connect(":memory:")
    update(db, 0, 0, [(i, f"set={n}") for i, n in enumerate(counts, 1)])
    duration = cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps
    start = previous = None
    histogram = [0] * 4
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if vision is None:
            if "areas" not in specs:
                view = cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA)
                boxes = detect(view, library())
                if len(boxes) != 3:
                    logger.warning("House layout unresolved. Showing pigs without inferring entries.")
                    boxes = {}
                # Coat centers can still be just outside a house when the pig disappears.
                areas = [dict(house=h, box=[x - 6, y - 6, w + 12, d + 12]) for h, (x, y, w, d) in boxes.items()]
                specs = dict(specs, areas=areas)
            vision = LastSeen(specs, counts)
        stamp = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if start is None:
            start = stamp
            previous = t = 0
        else:
            t = stamp - start if stamp - start > previous else previous + 1 / fps
        preview, actions = vision.process(frame, t)
        histogram[sum(p.state == "visible" for p in vision.tracker.tracks)] += 1
        rows = vision.rows(t, t)
        update(db, t, t - previous, actions, sightings=rows)
        pads = db.execute("SELECT h,n,seconds FROM pads ORDER BY h")
        status = "    ".join(f"H{h}  {n}  ({seconds:.1f}s)" for h, n, seconds in pads)
        cv2.rectangle(preview, (0, 283), (639, 316), (28, 27, 24), -1)
        cv2.putText(preview, f"{t:.2f}s   {status}", (12, 306), 0, 0.54, (50, 255, 255), 2)
        output.write(preview)
        previous = t
    if previous is not None:
        # Trust container duration only if decoding reached the expected end.
        tail = duration - previous
        if not 0 < tail <= 2 / fps:
            tail = 1 / fps
        update(db, previous + tail, tail)
    output.release()
    cap.release()
    logger.info("Frames with 0, 1, 2, 3 visible tracks %s", histogram)
    show(db, True)
    totals = db.execute("SELECT n,seconds FROM pads ORDER BY h").fetchall()
    db.close()
    return totals


def show(db, replaying=False):
    for i, state, h, x, y, seen, updated in db.execute("SELECT * FROM sightings ORDER BY id"):
        when = "unobserved"
        if seen is not None:
            when = f"{seen:.2f}s" if replaying else datetime.fromtimestamp(seen, timezone.utc).isoformat()
        area = f"H{h}" if h else "outside house areas"
        age = "" if replaying else f" (tracker updated {time.time() - updated:.0f}s ago)"
        logger.info(f"Track {i} {state} | {area} | {x},{y} at {when}{age}")
    for h, n, seconds, alert in db.execute("SELECT * FROM pads ORDER BY h"):
        detail = f"   {seconds:.3f} pig-seconds" if replaying else ""
        logger.info(f"House {h}   {n} inside   {seconds / 3600:.4f} / {max_hours():g} pig-hours   {alert}{detail}")


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
def main():
    """Track guinea pig occupancy and pad usage."""
    configure_logging()
    load_settings(ROOT / "settings.env")


def require_settings(*keys):
    for key in keys:
        if not os.getenv(key):
            raise click.UsageError(f"Set {key} in settings.env or export it in your shell")


@main.command()
def snapshot():
    """Save a camera frame to data/images/camera.jpg."""
    require_settings("RTSP_URL")
    cap = camera()
    try:
        ok, frame = cap.read()
    finally:
        cap.release()
    path = IMAGES / "camera.jpg"
    if not ok or not cv2.imwrite(str(path), cv2.resize(frame, (640, 360))):
        raise click.ClickException("Snapshot failed")
    logger.info("Saved %s", path)


@main.command()
@click.argument("seconds", type=float)
def record(seconds):
    """Record a camera clip for SECONDS."""
    require_settings("RTSP_URL")
    VIDEOS.mkdir(parents=True, exist_ok=True)
    name = str(VIDEOS / time.strftime("clip-%Y%m%d-%H%M%S.avi"))
    cap = camera()
    fps = cap.get(cv2.CAP_PROP_FPS) or 15
    output = cv2.VideoWriter(name, cv2.VideoWriter_fourcc(*"MJPG"), fps, (640, 360))
    try:
        if not output.isOpened():
            raise click.ClickException("Cannot create recording")
        for _ in range(round(fps * seconds)):
            ok, frame = cap.read()
            if not ok:
                raise click.ClickException("Recording interrupted")
            output.write(cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA))
    finally:
        output.release()
        cap.release()
    logger.info("Saved %s", name)


@main.command()
def test_ha():
    """Send a test notification to Home Assistant."""
    require_settings("HA_URL", "HA_TOKEN")
    notify(0, 0)
    logger.info("Sent Home Assistant test notification")


def read_areas():
    config = CONFIG / "areas.json"
    return json.loads(config.read_text()) if config.exists() else {}


@main.command()
def run():
    """Monitor the live camera and send pad notifications."""
    require_settings("RTSP_URL", "HA_URL", "HA_TOKEN")
    specs = read_areas()
    if not specs.get("references") or not specs.get("areas"):
        raise click.UsageError("Live tracking requires data/config/areas.json with house areas and empty references")
    monitor(specs)


@main.command("replay")
@click.argument("filename", type=click.Path(exists=True, dir_okay=False))
@click.option("--inside", nargs=3, type=int, default=(0, 0, 0), help="Initial counts for H1, H2 and H3.")
@click.option("--coats", is_flag=True, help="Use coat matching instead of the empty background.")
@click.option("--infrared", is_flag=True, help="Match infrared coat examples.")
@click.option(
    "--profiles",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Load coat examples from a profiles JSON file.",
)
def replay_command(filename, inside, coats, infrared, profiles):
    """Analyze a recording offline and write data/videos/review.avi."""
    specs = read_areas()
    if not specs:
        logger.info("No areas.json found. Using coat matching and detecting houses in the first frame.")
    if coats or infrared or profiles or not specs:
        sample = json.loads((CONFIG / "config.json").read_text())
        profiles = profiles or CONFIG / "pigs.json"
        if profiles.exists():
            sample = load_profiles(sample, profiles, infrared)
        elif infrared:
            raise click.UsageError(f"Export {profiles} from teach_pigs.html first")
        if specs:
            sample["areas"] = specs["areas"]
            sample["delay"] = specs.get("delay", 2)
        specs = sample
    replay(specs, filename, inside)


@main.command()
def status():
    """Show the latest tracks, occupancy and pad usage."""
    with closing(connect()) as db:
        show(db)


@main.command()
def history():
    """Show the 100 latest events in UTC and current status."""
    with closing(connect()) as db:
        for t, h, action, n, hours in db.execute("SELECT * FROM events ORDER BY rowid DESC LIMIT 100"):
            logger.info("%s %s %s %s %.4f", datetime.fromtimestamp(t, timezone.utc).isoformat(), h, action, n, hours)
        show(db)


def change_pad(house, action):
    with closing(connect()) as db:
        update(db, time.time(), 0, [(house, action)])
        show(db)


@main.command()
@click.argument("house", type=int)
def reset(house):
    """Reset pad usage for HOUSE while keeping its occupancy."""
    change_pad(house, "reset")


@main.command("set")
@click.argument("house", type=int)
@click.argument("count", type=int)
def set_count(house, count):
    """Set the current occupancy of HOUSE to COUNT."""
    change_pad(house, f"set={count}")


if __name__ == "__main__":
    main()
