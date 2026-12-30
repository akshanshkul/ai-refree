"""Hand-made labels of the table parts in pictures, for training a table finder.

Each label is a small JSON file next to the pictures, not a database row. Saving is
instant and works offline, and the folder can be copied to a training computer as it is.
"""
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
# Pictures that browsers and OpenCV cannot open. Counted, so that they are not lost quietly.
UNSUPPORTED = {".heic", ".heif", ".tif", ".tiff", ".raw", ".dng"}

# Same parts as "Mark the table", with the number of points in each. Near and far are
# as seen from the camera: the pin pads and pegs are at the sides between the competitors.
PARTS = {
    "pin_pad_near": 4, "pin_pad_far": 4, "elbow_pad_left": 4, "elbow_pad_right": 4,
    "peg_near": 1, "peg_far": 1, "centre_line": 2,
}

Point = tuple[float, float] | None  # share of width and height, None when hidden


class NoImage(Exception):
    pass


def image_path(name: str) -> Path:
    folder = settings.image_dir.resolve()
    path = (folder / name).resolve()
    if not path.is_relative_to(folder) or path.suffix.lower() not in IMAGE_SUFFIXES or not path.is_file():
        raise NoImage("No such picture")
    return path


def label_path(name: str) -> Path:
    relative = image_path(name).relative_to(settings.image_dir.resolve())
    return settings.image_dir / "labels" / f"{relative.as_posix()}.json"


def read_label(name: str) -> dict | None:
    path = label_path(name)
    label = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    # Labels made before the parts were renamed have to be made again.
    if label and label["points"] and label["points"].keys() != PARTS.keys():
        return None
    return label


def list_images() -> dict:
    folder = settings.image_dir.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    images, unsupported = [], 0
    for path in sorted(folder.rglob("*")):
        suffix = path.suffix.lower()
        if suffix in UNSUPPORTED:
            unsupported += 1
        elif suffix in IMAGE_SUFFIXES and path.is_file():
            name = path.relative_to(folder).as_posix()
            label = read_label(name)
            images.append({"name": name, "status": label["status"] if label else None,
                           "points": label["points"] if label else None})
    return {"folder": str(folder), "images": images, "unsupported": unsupported}


def in_order(points: list[Point]) -> list[Point]:
    """Four corners as top left, top right, bottom right, bottom left.

    The model learns each corner separately, so the order must always be the same.
    With a hidden corner the order cannot be worked out, and stays as it was clicked.
    """
    if None in points:
        return points
    cx = sum(p[0] for p in points) / 4
    cy = sum(p[1] for p in points) / 4
    around = sorted(points, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))  # clockwise on screen
    first = min(range(4), key=lambda i: around[i][0] + around[i][1])
    return around[first:] + around[:first]


def save_label(name: str, status: str, points: dict[str, list[Point]] | None) -> dict:
    path = label_path(name)
    label = {
        "image": name,
        "status": status,  # done, or skipped for a picture that is no use
        "points": {part: in_order(points[part]) if count == 4 else points[part]
                   for part, count in PARTS.items()} if points else None,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(label), encoding="utf-8")
    os.replace(temp, path)
    return label
