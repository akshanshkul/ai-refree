import numpy as np

from app.vision.body import ELBOWS, SHOULDERS, WRISTS, Person
from app.vision.overlay import annotated_jpeg, detect
from app.vision.pair import find_pair


def person(x, wrist, height=500, shoulder_y=200, other_wrist=None) -> Person:
    points = np.zeros((17, 3))
    for i, dx in zip(SHOULDERS, (-10, 10)):
        points[i] = (x + dx, shoulder_y, 0.9)
    points[ELBOWS[0]] = (x, shoulder_y + 120, 0.9)
    points[WRISTS[0]] = (*wrist, 0.9)
    if other_wrist:
        points[WRISTS[1]] = (*other_wrist, 0.9)
    return Person(0.9, np.array([x - 80, 100, x + 80, 100 + height]), 0, points)


def test_competitors_and_not_the_referee():
    left, right = person(200, (390, 260)), person(600, (410, 262))
    referee = person(400, (395, 255), height=350, shoulder_y=170, other_wrist=(405, 255))
    for order in ([left, referee, right], [referee, right, left]):
        pair = find_pair(order, 600)
        assert pair.left is left and pair.right is right
        assert pair.grip == (400, 261)


def test_nobody_is_guessed():
    assert find_pair([], 600) is None
    assert find_pair([person(200, (390, 260))], 600) is None
    # Two people whose hands do not meet.
    assert find_pair([person(200, (150, 400)), person(600, (650, 400))], 600) is None


def test_empty_picture():
    image = np.full((360, 640, 3), 120, np.uint8)
    assert detect(image) is None
    before = image.copy()
    assert annotated_jpeg(image, 960)[:2] == b"\xff\xd8"
    assert (image == before).all()  # the recorded picture is never drawn on


def test_video_still_shows_when_detection_fails(monkeypatch):
    from app.vision import overlay

    def broken(image):
        raise RuntimeError("no model")

    monkeypatch.setattr(overlay, "_failed", False)
    monkeypatch.setattr(overlay, "detect", broken)
    assert annotated_jpeg(np.zeros((90, 160, 3), np.uint8), 960)[:2] == b"\xff\xd8"
    assert overlay._failed
