import json

import cv2
import numpy as np
import pytest

from app.config import settings
from app.labels import PARTS, in_order

SQUARE = [(0.1, 0.1), (0.3, 0.12), (0.32, 0.2), (0.09, 0.18)]  # clockwise from top left


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "image_dir", tmp_path)
    (tmp_path / "hall 2").mkdir()
    for name in ("a.jpg", "hall 2/b#1.JPG"):
        cv2.imwrite(str(tmp_path / "x.jpg"), np.zeros((20, 30, 3), np.uint8))
        (tmp_path / "x.jpg").rename(tmp_path / name)
    (tmp_path / "phone.HEIC").write_bytes(b"x")
    return tmp_path


def marks(**changes):
    return {**{part: [[0.5, 0.5]] * n if n != 4 else SQUARE for part, n in PARTS.items()}, **changes}


@pytest.mark.parametrize("order", [(0, 1, 2, 3), (2, 3, 0, 1), (3, 2, 1, 0), (1, 0, 3, 2), (0, 2, 1, 3)])
def test_corners_get_one_order(order):
    assert in_order([SQUARE[i] for i in order]) == SQUARE


def test_hidden_corner_keeps_the_clicked_order():
    clicked = [SQUARE[0], None, SQUARE[2], SQUARE[3]]
    assert in_order(clicked) == clicked


def test_label_a_picture(client, folder):
    found = client.get("/api/images").json()
    assert [i["name"] for i in found["images"]] == ["a.jpg", "hall 2/b#1.JPG"] and found["unsupported"] == 1
    url = "/api/images/label/hall 2/b%231.JPG"
    assert client.get("/api/images/file/hall 2/b%231.JPG").status_code == 200
    assert client.get(url).json() is None
    body = {"status": "done", "points": marks(peg_near=[None], pin_pad_near=SQUARE[::-1])}
    assert client.put(url, json=body).status_code == 200
    saved = json.loads((folder / "labels" / "hall 2" / "b#1.JPG.json").read_text())
    assert saved["points"]["peg_near"] == [None]
    assert saved["points"]["pin_pad_near"] == [list(p) for p in SQUARE]
    assert client.get(url).json() == saved
    assert client.put("/api/images/label/a.jpg", json={"status": "skipped"}).status_code == 200
    assert [i["status"] for i in client.get("/api/images").json()["images"]] == ["skipped", "done"]


@pytest.mark.parametrize("points", [
    None, marks(peg_near=[]), marks(peg_near=[[1.2, 0]]), {"peg_near": [[0, 0]]},
    {part: [None] * n for part, n in PARTS.items()},
])
def test_unfinished_labels_are_refused(client, folder, points):
    assert client.put("/api/images/label/a.jpg", json={"status": "done", "points": points}).status_code == 422


def test_only_pictures_in_the_folder(client, folder):
    (folder.parent / "secret.jpg").write_bytes(b"x")
    for name in ("..%2Fsecret.jpg", "missing.jpg", "phone.HEIC", "labels"):
        assert client.get(f"/api/images/file/{name}").status_code == 404


def test_label_with_the_old_part_names_is_made_again(client, folder):
    (folder / "labels").mkdir()
    (folder / "labels" / "a.jpg.json").write_text(json.dumps({"status": "done", "points": {"pin_pad_left": SQUARE}}))
    assert client.get("/api/images").json()["images"][0]["status"] is None
    assert client.get("/api/images/label/a.jpg").json() is None


def test_pictures_from_a_video(video, tmp_path):
    import cv2

    from training.video_pictures import take

    assert take(video, tmp_path, every=0.4, most=3) == 3
    pictures = sorted(tmp_path.glob("*.jpg"))
    assert len(pictures) == 3
    assert cv2.imread(str(pictures[0])).shape == (96, 160, 3)


def test_training_set(folder, tmp_path):
    from app.labels import save_label
    from training.table_data import build, match_of, mirror

    left = marks(elbow_pad_left=[list(p) for p in SQUARE], peg_near=[None])
    turned = mirror(left)
    assert turned["elbow_pad_right"] == [[1 - x, y] for x, y in (SQUARE[1], SQUARE[0], SQUARE[3], SQUARE[2])]
    assert turned["peg_near"] == [None]
    assert mirror(turned)["elbow_pad_left"] == [pytest.approx(p) for p in SQUARE]

    assert match_of("internet/2-more/match012_3.jpg") == match_of("internet/1-first/match012.jpg")
    assert match_of("from_videos/final_00001200.jpg") == match_of("from_videos/final_00003400.jpg")
    assert match_of("IMG_1201.jpg") != match_of("IMG_1202.jpg")

    for n in range(6):
        for name in (f"match00{n}.jpg", f"match00{n}_2.jpg"):
            cv2.imwrite(str(folder / name), np.zeros((20, 30, 3), np.uint8))
            points = {part: [None] * count for part, count in PARTS.items()} | {"peg_near": [[0.5, 0.25]]}
            save_label(name, "done", points)
    save_label("a.jpg", "skipped", None)
    out = tmp_path / "set"
    assert build(folder, out) == (10, 2)
    assert {match_of(p.name.split("_", 1)[1]) for p in (out / "images" / "val").iterdir()} == {"match004"}
    assert len(list((out / "labels" / "train").iterdir())) == 20  # with the mirrored copies
    for path in (out / "labels" / "train").iterdir():  # only the visible part is in it
        assert path.read_text() == "4 0.5 0.25 0.08 0.08 0.5 0.25 2 0 0 0 0 0 0 0 0 0\n"


def test_suggestions_need_a_trained_model(client, folder, monkeypatch):
    from app.api import routes

    monkeypatch.setattr(routes, "trained", lambda: False)
    assert client.get("/api/images").json()["can_suggest"] is False
    assert client.get("/api/images/suggest/a.jpg").status_code == 409
    monkeypatch.setattr(routes, "trained", lambda: True)
    monkeypatch.setattr(routes, "find_table", lambda image: {"peg_near": [(0.5, 0.5)], "peg_far": None})
    points = client.get("/api/images/suggest/a.jpg").json()["points"]
    assert points == {part: [None] * n for part, n in PARTS.items()} | {"peg_near": [[0.5, 0.5]]}
