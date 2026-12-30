"""Draws what the app finds onto the picture it was found in, so that the two always match."""
import logging
import threading

import cv2
import numpy as np

from app.config import ROOT
from app.vision.body import ELBOWS, SHOULDERS, WRISTS, Person, PoseModel
from app.vision.pair import Pair, find_pair
from app.vision.table import Table, find_table

BLUE, RED, YELLOW = (163, 79, 31), (38, 46, 190), (74, 210, 255)  # as on the dashboard, in BGR
WHITE = (255, 255, 255)

log = logging.getLogger(__name__)

_lock = threading.Lock()
_model: PoseModel | None = None
_failed = False


def detect(image: np.ndarray) -> Pair | None:
    global _model
    with _lock:  # one picture at a time, also with several dashboards open
        if _model is None:
            _model = PoseModel(ROOT / "models" / "yolo26s-pose.onnx")
            log.warning("Detection runs on the %s", _model.device)
        people = _model.find(image)
    return find_pair(people, image.shape[0])


def _arm(image: np.ndarray, person: Person, arm: int, colour, width: int) -> None:
    joints = [SHOULDERS[arm], ELBOWS[arm], WRISTS[arm]]
    at = {j: tuple(int(v) for v in person.points[j, :2]) for j in joints if person.seen(j)}
    for a, b in zip(joints, joints[1:]):
        if a in at and b in at:
            cv2.line(image, at[a], at[b], WHITE, width + 3, cv2.LINE_AA)
            cv2.line(image, at[a], at[b], colour, width, cv2.LINE_AA)
    for point in at.values():
        cv2.circle(image, point, width + 3, WHITE, -1, cv2.LINE_AA)
        cv2.circle(image, point, width + 1, colour, -1, cv2.LINE_AA)


def draw_table(image: np.ndarray, table: Table) -> None:
    h, w = image.shape[:2]
    width = max(1, w // 400)
    for part, own in table.items():
        points = [(int(p[0] * w), int(p[1] * h)) for p in own or [] if p]
        colour = {"elbow_pad_left": (255, 176, 127), "elbow_pad_right": (149, 156, 255)}.get(part, YELLOW if "pin" not in part else WHITE)
        if len(points) > 1:
            cv2.polylines(image, [np.array(points)], len(points) == 4, colour, width + 1, cv2.LINE_AA)
        for point in points:
            cv2.circle(image, point, width + 2, colour, -1, cv2.LINE_AA)


def draw(image: np.ndarray, pair: Pair | None) -> None:
    width = max(2, image.shape[1] // 240)
    if pair is None:
        cv2.putText(image, "Competitors not found", (12, image.shape[0] - 14), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(image, "Competitors not found", (12, image.shape[0] - 14), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, WHITE, 1, cv2.LINE_AA)
        return
    for person, pulling, colour in ((pair.left, pair.left_arm, BLUE), (pair.right, pair.right_arm, RED)):
        _arm(image, person, 1 - pulling, colour, max(1, width // 2))
        _arm(image, person, pulling, colour, width)
    grip = tuple(int(v) for v in pair.grip)
    cv2.circle(image, grip, width * 4, YELLOW, max(2, width // 2), cv2.LINE_AA)


def annotated_jpeg(image: np.ndarray, max_width: int) -> bytes:
    h, w = image.shape[:2]
    if w > max_width:
        image = cv2.resize(image, (max_width, round(h * max_width / w)), interpolation=cv2.INTER_AREA)
    else:
        image = image.copy()  # the original is also being recorded
    global _failed
    if not _failed:
        try:
            pair, table = detect(image), find_table(image)  # both before drawing on it
            if table:
                draw_table(image, table)
            draw(image, pair)
        except Exception:  # the match must go on without detection
            _failed = True
            log.exception("Detection does not work on this computer, showing the plain video")
    return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
