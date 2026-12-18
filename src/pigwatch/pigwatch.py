import argparse
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

import cv2

from pigwatch.coats import load_profiles
from pigwatch.houses import detect, library
from pigwatch.lastseen import LastSeen
from pigwatch.paths import CONFIG, IMAGES, ROOT, VIDEOS

LIMIT = float(os.getenv("MAX_HOURS", "24"))
DB = ROOT / "pads.sqlite3"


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


def update(db, t, elapsed, actions=(), limit=LIMIT, sightings=None):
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
            print(round(t, 3), h, action, n, flush=True)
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
            print("HA delivery failed", type(error).__name__, flush=True)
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
                print("Stream unavailable, retrying in 5 s", flush=True)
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
    cap = cv2.VideoCapture(filename)
    if not cap.isOpened():
        raise SystemExit("Cannot read clip")
    fps = cap.get(cv2.CAP_PROP_FPS) or 15
    VIDEOS.mkdir(parents=True, exist_ok=True)
    output = cv2.VideoWriter(str(VIDEOS / "review.avi"), cv2.VideoWriter_fourcc(*"MJPG"), fps, (640, 360))
    if not output.isOpened():
        raise SystemExit("Cannot write review.avi")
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
                    print("House layout unresolved. Showing pigs without inferring entries.")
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
    print("Frames with 0, 1, 2, 3 visible tracks", histogram)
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
        print(f"Track {i} {state} | {area} | {x},{y} at {when}{age}")
    for h, n, seconds, alert in db.execute("SELECT * FROM pads ORDER BY h"):
        detail = f"   {seconds:.3f} pig-seconds" if replaying else ""
        print(f"House {h}   {n} inside   {seconds / 3600:.4f} / {LIMIT:g} pig-hours   {alert}{detail}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices="snapshot record run replay status history reset set test-ha".split())
    parser.add_argument("args", nargs="*")
    parser.add_argument("--inside", nargs=3, type=int, default=[0, 0, 0])
    parser.add_argument("--coats", action="store_true")
    parser.add_argument("--infrared", action="store_true")
    parser.add_argument("--profiles", type=Path)
    args = parser.parse_args()
    if args.infrared or args.profiles:
        args.coats = True
    cmd = args.command
    if cmd == "snapshot":
        cap = camera()
        ok, frame = cap.read()
        cap.release()
        if not ok or not cv2.imwrite(str(IMAGES / "camera.jpg"), cv2.resize(frame, (640, 360))):
            raise SystemExit("Snapshot failed")
    elif cmd == "record":
        cap = camera()
        fps = cap.get(cv2.CAP_PROP_FPS) or 15
        VIDEOS.mkdir(parents=True, exist_ok=True)
        name = str(VIDEOS / time.strftime("clip-%Y%m%d-%H%M%S.avi"))
        output = cv2.VideoWriter(name, cv2.VideoWriter_fourcc(*"MJPG"), fps, (640, 360))
        if not output.isOpened():
            raise SystemExit("Cannot create recording")
        try:
            for _ in range(round(fps * float(args.args[0]))):
                ok, frame = cap.read()
                if not ok:
                    raise SystemExit("Recording interrupted")
                output.write(cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA))
        finally:
            output.release()
            cap.release()
            print(name)
    elif cmd == "test-ha":
        notify(0, 0)
    elif cmd in ("run", "replay"):
        config = CONFIG / "areas.json"
        specs = json.loads(config.read_text()) if config.exists() else {}
        if cmd == "replay" and not specs:
            print("No areas.json found. Using coat matching and detecting houses in the first frame.")
            args.coats = True
        if args.coats:
            if cmd == "run":
                parser.error("Coat samples are currently for replay only")
            sample = json.loads((CONFIG / "config.json").read_text())
            profiles = args.profiles or (CONFIG / "pigs.json")
            if profiles.exists() or args.profiles or args.infrared:
                if not profiles.exists():
                    parser.error(f"Export {profiles} from teach_pigs.html first")
                sample = load_profiles(sample, profiles, args.infrared)
            if specs:
                sample["areas"] = specs["areas"]
                sample["delay"] = specs.get("delay", 2)
            specs = sample
        if cmd == "run":
            if not specs.get("references") or not specs.get("areas"):
                parser.error("Live tracking requires data/config/areas.json with house areas and empty references")
            monitor(specs)
        else:
            replay(specs, args.args[0], args.inside)
    else:
        db = connect()
        if cmd == "history":
            for t, h, action, n, hours in db.execute("SELECT * FROM events ORDER BY rowid DESC LIMIT 100"):
                print(datetime.fromtimestamp(t, timezone.utc).isoformat(), h, action, n, round(hours, 4))
        elif cmd in ("set", "reset"):
            h = int(args.args[0])
            action = "reset" if cmd == "reset" else f"set={int(args.args[1])}"
            update(db, time.time(), 0, [(h, action)])
        show(db)


if __name__ == "__main__":
    main()
