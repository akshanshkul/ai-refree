"""Picks the two competitors out of everyone in the picture."""
from dataclasses import dataclass
from itertools import combinations

import numpy as np

from app.vision.body import SHOULDERS, WRISTS, Person


@dataclass(frozen=True)
class Pair:
    left: Person  # as seen in the picture
    right: Person
    left_arm: int  # 0 or 1: which arm of the person holds the opponent's hand
    right_arm: int
    grip: tuple[float, float]  # between the two wrists


def _middle(person: Person) -> np.ndarray | None:
    seen = [person.points[i, :2] for i in SHOULDERS if person.seen(i)]
    return np.mean(seen, axis=0) if seen else None


def find_pair(people: list[Person], picture_height: int) -> Pair | None:
    """The two people whose wrists meet, one on each side of the grip.

    The referee's hands are often on the grip as well, but the referee stands behind
    it, not to one side, and spectators are smaller and further from it.
    """
    best, best_cost = None, 1.2
    for a, b in combinations(people, 2):
        ma, mb = _middle(a), _middle(b)
        if ma is None or mb is None:
            continue
        if ma[0] > mb[0]:
            a, b, ma, mb = b, a, mb, ma
        size = max(np.linalg.norm(mb - ma), 1.0)
        for i, wa in enumerate(WRISTS):
            for j, wb in enumerate(WRISTS):
                if not (a.seen(wa) and b.seen(wb)):
                    continue
                pa, pb = a.points[wa, :2], b.points[wb, :2]
                grip = (pa + pb) / 2
                # 0.5 when the grip is exactly between them, 0 when it is in line with one of them.
                between = min(grip[0] - ma[0], mb[0] - grip[0]) / size
                if between < 0.1:
                    continue
                apart = np.linalg.norm(pa - pb) / size
                heights = sorted((a.box[3] - a.box[1], b.box[3] - b.box[1]))
                unequal = 1 - heights[0] / max(heights[1], 1.0)
                small = 1 - min(1.0, heights[1] / (picture_height * 0.6))
                cost = 1.5 * apart + (0.5 - between) + 0.5 * unequal + 0.5 * small
                if cost < best_cost:
                    best, best_cost = Pair(a, b, i, j, (float(grip[0]), float(grip[1]))), cost
    return best
