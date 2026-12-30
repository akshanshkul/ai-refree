"""Finds people and their shoulders, elbows and wrists in a picture, with a ready-made model."""
import logging
import os
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

SIZE = 640
# Places in the model's list of 17 body points.
SHOULDERS, ELBOWS, WRISTS = (5, 6), (7, 8), (9, 10)
SEEN = 0.4  # below this the model is guessing where a point is


@dataclass(frozen=True)
class Person:
    score: float
    box: np.ndarray  # x1, y1, x2, y2 in pixels
    kind: int  # always 0 for people
    points: np.ndarray  # 17 for a person, x (x, y, confidence), in pixels

    def seen(self, index: int) -> bool:
        return self.points[index, 2] >= SEEN


def open_session(path: Path):
    """Use the graphics card if this onnxruntime can, otherwise the processor."""
    import onnxruntime  # here, so that the app still starts if it cannot load on this computer

    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    blank = np.zeros((1, 3, SIZE, SIZE), np.float32)
    for provider in ("CUDAExecutionProvider", "DmlExecutionProvider"):
        if provider not in onnxruntime.get_available_providers():
            continue
        try:
            options.enable_mem_pattern = False  # needed by DirectML
            session = onnxruntime.InferenceSession(str(path), options, providers=[provider, "CPUExecutionProvider"])
            session.run(None, {session.get_inputs()[0].name: blank})  # some drivers fail only here
            return session
        except Exception as exc:
            log.warning("The graphics card cannot run the model, using the processor: %s", exc)
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    # Leave room for video playback and recording.
    options.intra_op_num_threads = max(1, (os.cpu_count() or 4) // 2)
    return onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


class PoseModel:
    """Finds things with a fixed set of points: people, or the table."""

    def __init__(self, path: Path):
        self.session = open_session(path)
        self.input = self.session.get_inputs()[0].name

    @property
    def device(self) -> str:
        return "processor" if self.session.get_providers()[0] == "CPUExecutionProvider" else "graphics card"

    def find(self, image: np.ndarray, min_score: float = 0.3, points: int = 17) -> list[Person]:
        h, w = image.shape[:2]
        scale = min(SIZE / w, SIZE / h)
        nw, nh = round(w * scale), round(h * scale)
        left, top = (SIZE - nw) // 2, (SIZE - nh) // 2
        canvas = np.full((SIZE, SIZE, 3), 114, np.uint8)
        canvas[top:top + nh, left:left + nw] = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_LINEAR)
        tensor = canvas[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255
        rows = self.session.run(None, {self.input: tensor})[0][0].T
        kinds = rows.shape[1] - 4 - 3 * points
        scores = rows[:, 4:4 + kinds].max(axis=1)
        rows, scores = rows[scores >= min_score], scores[scores >= min_score]
        kind = rows[:, 4:4 + kinds].argmax(axis=1)
        boxes = np.column_stack([rows[:, 0] - rows[:, 2] / 2, rows[:, 1] - rows[:, 3] / 2, rows[:, 2], rows[:, 3]])
        keep = cv2.dnn.NMSBoxesBatched(boxes.tolist(), scores.tolist(), kind.tolist(), min_score, 0.6) if len(rows) else []
        people = []
        for i in np.array(keep, dtype=int).flatten():
            spots = rows[i, 4 + kinds:].reshape(points, 3).copy()
            spots[:, 0] = (spots[:, 0] - left) / scale
            spots[:, 1] = (spots[:, 1] - top) / scale
            x, y, bw, bh = boxes[i]
            box = (np.array([x, y, x + bw, y + bh]) - [left, top, left, top]) / scale
            people.append(Person(float(scores[i]), box, int(kind[i]), spots))
        return people
