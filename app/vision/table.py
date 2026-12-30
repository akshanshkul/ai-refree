"""Finds the table and its parts in a picture, with the model that training/train_table.py makes."""
import threading
from pathlib import Path

import numpy as np

from app.config import ROOT
from app.labels import PARTS
from app.vision.body import PoseModel

MODEL = ROOT / "models" / "table.onnx"
SURE = 0.35  # a part below this score is left out, not guessed

# For each part its points as shares of width and height. None for a part that is not found.
Table = dict[str, list[tuple[float, float] | None] | None]

_lock = threading.Lock()
_loaded: tuple[float, "TableFinder"] | None = None


class TableFinder:
    def __init__(self, path: Path):
        self.model = PoseModel(path)

    def find(self, image: np.ndarray) -> Table | None:
        """The parts that can be seen, or None when there is no table."""
        h, w = image.shape[:2]
        table: Table = dict.fromkeys(PARTS)
        names = list(PARTS)
        for found in sorted(self.model.find(image, SURE, max(PARTS.values())), key=lambda f: f.score):
            part = names[found.kind]
            points = [(float(x / w), float(y / h)) if 0 <= x <= w and 0 <= y <= h else None
                      for x, y, _ in found.points[:PARTS[part]]]
            if any(points):
                table[part] = points  # the surest comes last and stays
        return table if any(table.values()) else None


def trained() -> bool:
    return MODEL.is_file()


def find_table(image: np.ndarray) -> Table | None:
    global _loaded
    if not trained():
        return None
    with _lock:
        made = MODEL.stat().st_mtime
        if _loaded is None or _loaded[0] != made:  # trained again since
            _loaded = (made, TableFinder(MODEL))
        return _loaded[1].find(image)
