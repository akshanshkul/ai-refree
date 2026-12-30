"""Turns the labels from the Table labels page into a training set for the table finder.

Each table part is its own kind of object with up to 4 points. A part that is covered is
then simply not found. (One object with all points was tried first: it always guessed
covered parts instead of leaving them out.)
"""
import json
import re
import shutil
from pathlib import Path

import cv2
import numpy as np

from app.labels import PARTS

MOST_POINTS = max(PARTS.values())

# What each point becomes when the picture is mirrored, so that mirrored copies can be used too.
MIRRORED_PART = {"elbow_pad_left": "elbow_pad_right", "elbow_pad_right": "elbow_pad_left"}
MIRRORED_CORNER = {4: [1, 0, 3, 2], 2: [0, 1], 1: [0]}


def mirror(points: dict[str, list]) -> dict[str, list]:
    """The labels for the mirrored picture, where the left elbow pad is the right one."""
    flipped = {}
    for part, own in points.items():
        turned = [own[n] and [1 - own[n][0], own[n][1]] for n in MIRRORED_CORNER[PARTS[part]]]
        flipped[MIRRORED_PART.get(part, part)] = turned
    return flipped


def match_of(name: str | Path) -> str:
    """Pictures of one match look alike, so they must not be split over training and checking."""
    path = Path(name)
    if path.parent.name == "from_videos":  # made by video_pictures.py: video name, then the time
        return re.sub(r"_\d{8}$", "", path.stem)
    return re.sub(r"^(match\d+)_\d+$", r"\1", path.stem)


def yolo_lines(points: dict[str, list]) -> str:
    """One line for each part that can be seen: kind, box, then x, y and visible for 4 points."""
    lines = []
    for kind, part in enumerate(PARTS):
        own = points[part]
        if not any(own):
            continue
        seen = np.array([p for p in own if p])
        low, high = seen.min(axis=0), seen.max(axis=0)
        room = np.maximum((high - low) * 0.15, 0.04)  # a peg is one point, so the box makes it an object
        low, high = np.clip(low - room, 0, 1), np.clip(high + room, 0, 1)
        numbers = [*((low + high) / 2), *(high - low)]
        for p in [*own, *[None] * (MOST_POINTS - len(own))]:
            numbers += [*p, 2] if p else [0, 0, 0]
        lines.append(f"{kind} " + " ".join(f"{n:.6g}" for n in numbers) + "\n")
    return "".join(lines)


def read_labels(images: Path) -> list[tuple[Path, dict]]:
    found = []
    for path in sorted((images / "labels").rglob("*.json")):
        label = json.loads(path.read_text(encoding="utf-8"))
        picture = images / label["image"]
        if label["status"] != "done" or not picture.is_file() or label["points"].keys() != PARTS.keys():
            continue
        if any(p for own in label["points"].values() for p in own):
            found.append((picture, label["points"]))
    return found


def build(images: Path, out: Path, check_share: float = 0.2) -> tuple[int, int]:
    """Writes the training set. Returns how many pictures are for training and for checking."""
    labels = read_labels(images)
    matches = sorted({match_of(p) for p, _ in labels})
    every = max(2, round(1 / check_share))
    checking = set(matches[every - 1::every])  # evenly spread, and the same matches every time
    shutil.rmtree(out, ignore_errors=True)
    counts = {"train": 0, "val": 0}
    for i, (picture, points) in enumerate(labels):
        part = "val" if match_of(picture) in checking else "train"
        for kind in ("images", "labels"):
            (out / kind / part).mkdir(parents=True, exist_ok=True)
        name = f"{i:05d}_{picture.stem}"
        shutil.copyfile(picture, out / "images" / part / (name + picture.suffix.lower()))
        (out / "labels" / part / f"{name}.txt").write_text(yolo_lines(points))
        if part == "train":  # a mirrored copy doubles the examples
            image = cv2.imdecode(np.fromfile(picture, np.uint8), cv2.IMREAD_COLOR)
            cv2.imencode(".jpg", image[:, ::-1])[1].tofile(out / "images" / part / f"{name}_mirrored.jpg")
            (out / "labels" / part / f"{name}_mirrored.txt").write_text(yolo_lines(mirror(points)))
        counts[part] += 1
    (out / "data.yaml").write_text(
        f"path: {json.dumps(out.resolve().as_posix())}\ntrain: images/train\nval: images/val\n"
        f"kpt_shape: [{MOST_POINTS}, 3]\nflip_idx: {list(range(MOST_POINTS))}\nnames:\n"
        + "".join(f"  {i}: {part}\n" for i, part in enumerate(PARTS)), encoding="utf-8")
    return counts["train"], counts["val"]


def check(images: Path, find, folder: Path, only: Path) -> dict[str, dict]:
    """Compares the model with the hand-made labels, and draws both for looking at.

    `only` is the folder with the pictures the model did not train on.
    Distances are shares of the table's size, so they mean the same in close and wide pictures.
    """
    from app.vision.overlay import draw_table

    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    results = {part: {"visible": 0, "found": 0, "invented": 0, "off": []} for part in PARTS}
    keep = {re.sub(r"^\d+_", "", p.stem) for p in only.iterdir()}
    for picture, points in read_labels(images):
        if picture.stem not in keep:
            continue
        image = cv2.imdecode(np.fromfile(picture, np.uint8), cv2.IMREAD_COLOR)
        h, w = image.shape[:2]
        table = find(image)
        seen = np.array([(p[0] * w, p[1] * h) for own in points.values() for p in own if p])
        size = max(float(np.linalg.norm(seen.max(axis=0) - seen.min(axis=0))), 0.1 * w)
        for part, own in points.items():
            guess, row = table and table[part], results[part]
            if any(own):
                row["visible"] += 1
                if guess:
                    row["found"] += 1
                    row["off"] += [float(np.hypot((g[0] - p[0]) * w, (g[1] - p[1]) * h)) / size
                                   for p, g in zip(own, guess) if p and g]
            elif guess:
                row["invented"] += 1
        if table:
            draw_table(image, table)
        for p in seen:
            cv2.circle(image, (int(p[0]), int(p[1])), max(2, w // 200), (80, 220, 80), -1, cv2.LINE_AA)
        cv2.imencode(".jpg", image)[1].tofile(folder / f"{picture.stem}.jpg")
    return results
