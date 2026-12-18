import json
from itertools import combinations
from math import dist
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
import rich_click as click

from pigwatch.log import configure_logging, logger
from pigwatch.paths import CONFIG, IMAGES, VIEWS


def read_image(path):
    frame = cv2.imread(str(path))
    if frame is None:
        raise click.ClickException(f"Cannot open {path}")
    return cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA)


def center(box):
    x, y, w, h = box
    return x+w/2, y+h/2


def features(frame):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.GaussianBlur(gray, (3, 3), 0)


def locate(frame, samples):
    image = features(frame)[60:265]
    matches = []
    for sample in samples:
        patch = features(sample)
        for scale in (0.75, 0.85, 0.93, 1, 1.08, 1.16, 1.25, 1.35):
            resized = cv2.resize(patch, None, fx=scale, fy=scale)
            h, w = resized.shape
            if h > image.shape[0] or w > image.shape[1] or resized.std() < 4:
                continue
            scores = cv2.matchTemplate(image, resized, cv2.TM_CCOEFF_NORMED)
            for _ in range(2):
                _, score, _, (x, y) = cv2.minMaxLoc(scores)
                matches.append((score, [x, y+60, w, h]))
                scores[max(y-h//2, 0):y+h//2+1, max(x-w//2, 0):x+w//2+1] = -1
    if not matches:
        return None, 0
    score, box = max(matches)
    for value, other in matches:
        if dist(center(box), center(other)) > min(box[2:])*0.55 and score-value < 0.08:
            return None, score
    return box if score >= 0.66 else None, score


def detect(frame, library):
    result = {}
    for house in (1, 2, 3):
        box, score = locate(frame, library[house])
        if box:
            result[house] = box
        logger.info(f"H{house}   {score:.3f}   {box or 'unresolved'}")
    for a, b in combinations(list(result), 2):
        x, y, w, h = result[a]
        u, v, s, t = result[b]
        area = max(0, min(x+w, u+s)-max(x, u)) * max(0, min(y+h, v+t)-max(y, v))
        if area > 0.4 * min(w*h, s*t):
            logger.warning(f"H{a} and H{b} conflict")
            return {}
    return result


def library():
    return {i: [cv2.imread(str(p)) for p in VIEWS.glob(f"H{i}_*.png")] for i in (1, 2, 3)}


def teach(frame, areas):
    VIEWS.mkdir(exist_ok=True)
    for entry in areas:
        x, y, w, h = entry["box"]
        path = VIEWS / f"H{entry['house']}_{uuid4().hex[:8]}.png"
        if not cv2.imwrite(str(path), frame[y:y+h, x:x+w]):
            raise OSError(path)
        logger.info("Added %s", path)


def configure(frame, boxes):
    target = CONFIG / "areas.json"
    settings = json.loads(target.read_text()) if target.exists() else {}
    name = f"empty-{uuid4().hex[:8]}.png"
    if not cv2.imwrite(str(IMAGES / name), frame):
        raise OSError(IMAGES / name)
    settings["references"] = [name]
    settings["areas"] = [dict(house=h, box=boxes[h]) for h in (1, 2, 3)]
    if target.exists():
        target.replace(CONFIG / f"areas-{uuid4().hex[:8]}.bak")
    target.write_text(json.dumps(settings, indent=2))
    logger.info("Saved %s and %s", target, IMAGES / name)


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("image", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--teach", "marks", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Add house templates using a marks JSON file.")
@click.option("--apply", is_flag=True, help="Save the detected areas and the empty reference image.")
def main(image, marks, apply):
    """Locate houses and write a preview to data/images/house-map.jpg."""
    configure_logging()
    frame = read_image(image)
    if marks:
        teach(frame, json.loads(marks.read_text())["areas"])
    boxes = detect(frame, library())
    preview = cv2.resize(frame, (1280, 720))
    for house, box in boxes.items():
        x, y, w, h = [2*v for v in box]
        color = [(194, 235, 65), (45, 205, 255), (255, 166, 115)][house-1]
        cv2.rectangle(preview, (x, y), (x+w, y+h), color, 2)
        cv2.rectangle(preview, (x, y-27), (x+45, y), color, -1)
        cv2.putText(preview, f"H{house}", (x+5, y-6), 0, 0.66, (15, 25, 33), 2, cv2.LINE_AA)
    if not cv2.imwrite(str(IMAGES / "house-map.jpg"), preview):
        raise OSError(IMAGES / "house-map.jpg")
    if len(boxes) != 3:
        raise click.ClickException("Layout unresolved. Settings unchanged. Teach a new view or inspect house-map.jpg.")
    if apply:
        configure(frame, boxes)


if __name__ == "__main__":
    main()
