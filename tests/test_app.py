"""Whole matches through the API, as the dashboard runs them."""
import http.server
import json
import threading
import time

import pytest

from app.cameras.file import VideoFile
from app.config import settings
from tests.helpers import FPS, FakeCamera, frame_number, wait_for


def ok(response):
    assert response.status_code < 300, response.text
    return response.json()


def add_camera(client, kind="usb", source="0", name="Front"):
    camera = ok(client.post("/api/cameras", json={"name": name, "kind": kind, "source": str(source)}))
    wait_for(lambda: client.get(f"/api/cameras/{camera['id']}/frame.jpg").status_code == 200)
    return camera["id"]


def open_match(client, *cameras, **extra):
    match = ok(client.post("/api/matches", json={
        "left_name": "Asha", "right_name": "Ravi", "camera_ids": list(cameras), **extra}))
    ok(client.post(f"/api/matches/{match['id']}/setup"))
    return f"/api/matches/{match['id']}"


def clips_done(client, url):
    def check():
        match = ok(client.get(url))
        clips = [c for e in match["events"] for c in e["clips"]]
        return match if clips and all(c["status"] != "pending" for c in clips) else None
    return wait_for(check, 25)


def first_number(client, clip, tmp_path):
    path = tmp_path / f"{clip['id']}.mp4"
    path.write_bytes(client.get(f"/api/clips/{clip['id']}/video").content)
    video = VideoFile(path)
    number = frame_number(video.image(video.next()))
    video.close()
    return number


def test_match_from_a_video_file(client, video, tmp_path):
    camera = add_camera(client, "file", video)
    url = open_match(client, camera)
    assert client.post(f"{url}/go").status_code == 409  # Ready comes first
    assert client.post(f"{url}/events", json={"type": "foul", "side": "left"}).status_code == 409
    ok(client.post(f"{url}/ready"))
    client.post("/api/transport", json={"action": "seek", "value": 6.0})
    wait_for(lambda: client.app.state.matches.now() == pytest.approx(6.0, abs=0.001))
    assert ok(client.post(f"{url}/go"))["go_t"] == pytest.approx(6.0, abs=0.001)
    for _ in range(3):
        client.post("/api/transport", json={"action": "step", "value": 1})
    wait_for(lambda: client.app.state.matches.now() == pytest.approx(6.0 + 3 / FPS, abs=0.001))
    match = ok(client.post(f"{url}/events", json={"type": "pin", "side": "right"}))
    assert match["state"] == "paused"
    match = clips_done(client, url)
    clip = match["events"][0]["clips"][0]
    assert clip["start_t"] == pytest.approx(1.12, abs=0.001)
    assert clip["duration"] == pytest.approx(8.04, abs=0.05)
    assert first_number(client, clip, tmp_path) == 28
    assert client.get("/api/cameras").json()[0]["go_marks"] == [6.0]
    assert client.post(f"{url}/finish", json={"reason": "pin"}).status_code == 422
    assert ok(client.post(f"{url}/finish", json={"reason": "pin", "winner": "right"}))["state"] == "finished"


def test_repeat_presses_go_at_the_same_moment(client, video):
    camera = add_camera(client, "file", video)
    url = open_match(client, camera)
    ok(client.post(f"{url}/ready"))
    client.post("/api/transport", json={"action": "seek", "value": 4.0})
    wait_for(lambda: client.app.state.matches.now() == pytest.approx(4.0, abs=0.001))
    ok(client.post(f"{url}/go"))
    ok(client.post(f"{url}/finish", json={"reason": "no_result"}))
    client.post("/api/transport", json={"action": "rate", "value": 2})
    again = ok(client.post(f"{url}/repeat"))
    live = wait_for(lambda: (m := ok(client.get(f"/api/matches/{again['id']}")))["state"] == "live" and m)
    assert live["go_t"] == pytest.approx(4.0, abs=0.001)


def test_live_match_with_two_cameras(client, tmp_path):
    cameras = [add_camera(client), add_camera(client, source="1", name="Opposite")]
    url = open_match(client, *cameras)
    ok(client.post(f"{url}/ready"))
    ok(client.post(f"{url}/go"))
    time.sleep(1.5)
    match = ok(client.post(f"{url}/events", json={"type": "pin", "side": "left"}))
    t = match["events"][0]["t"]
    # Finishing at once must not cut off the end of the clip.
    ok(client.post(f"{url}/finish", json={"reason": "pin", "winner": "left"}))
    match = clips_done(client, url)
    clips = match["events"][0]["clips"]
    assert {c["camera_id"] for c in clips} == set(cameras)
    for clip in clips:
        assert clip["status"] == "ready"
        assert clip["start_t"] + clip["duration"] == pytest.approx(t + settings.clip_after_s, abs=0.15)
    assert [r["status"] for r in match["recordings"]] == ["ready", "ready"]
    assert client.get(f"/api/recordings/{match['recordings'][0]['id']}/video").status_code == 200
    # An event found while watching the recording afterwards.
    match = ok(client.post(f"{url}/missed-event", json={"type": "elbow", "side": "right", "t": 1.0}))
    assert match["events"][0]["source"] == "missed"
    assert all(c["status"] == "ready" for c in clips_done(client, url)["events"][0]["clips"])


def test_lost_camera_does_not_stop_the_match(client):
    camera = add_camera(client)
    url = open_match(client, camera)
    ok(client.post(f"{url}/ready"))
    ok(client.post(f"{url}/go"))
    time.sleep(0.5)
    FakeCamera.lost.set()
    wait_for(lambda: client.get("/api/cameras").json()[0]["status"] == "lost")
    assert ok(client.post(f"{url}/events", json={"type": "warning", "side": "left"}))["state"] == "live"
    FakeCamera.lost.clear()
    wait_for(lambda: client.get("/api/cameras").json()[0]["status"] == "ok")
    ok(client.post(f"{url}/finish", json={"reason": "no_result"}))
    assert clips_done(client, url)["events"][0]["clips"][0]["status"] == "ready"


def test_app_closed_during_a_match(client):
    camera = add_camera(client)
    url = open_match(client, camera)
    ok(client.post(f"{url}/ready"))
    time.sleep(0.5)
    ok(client.post(f"{url}/events", json={"type": "false_start", "side": "left"}))
    service = client.app.state.matches
    # As after a crash: nothing was closed or tidied up.
    active, service.active = service.active, None
    service._stop_listening(active)
    next(iter(active.recorders.values())).close()
    service._recover()
    match = ok(client.get(url))
    assert (match["state"], match["reason"]) == ("finished", "interrupted")
    assert clips_done(client, url)["events"][0]["clips"][0]["status"] == "ready"


def test_review_changes_the_label_and_the_tally(client, video):
    camera = add_camera(client, "file", video)
    url = open_match(client, camera)
    ok(client.post(f"{url}/ready"))
    ok(client.post(f"{url}/events", json={"type": "foul", "side": "left"}))
    match = ok(client.post(f"{url}/events", json={"type": "foul", "side": "left"}))
    assert match["tally"]["left"]["lost_on_fouls"]
    first, second = (f"/api/events/{e['id']}/review" for e in match["events"])
    assert not ok(client.post(first, json={"verdict": "wrong"}))["tally"]["left"]["lost_on_fouls"]
    match = ok(client.post(second, json={
        "verdict": "correct", "corrected_type": "elbow", "corrected_side": "right", "corrected_t": 1.25}))
    label = next(e["label"] for e in match["events"] if e["label"]["type"] == "elbow")
    assert (label["side"], label["t"]) == ("right", 1.25)
    from app.db.session import Session
    from training.export_labels import rows
    clips_done(client, url)
    with Session() as db:
        assert sorted((r[3], r[5]) for r in rows(db)) == [("elbow", 1), ("foul", 0)]


def test_dummy_detector_raises_one_alert(client, video, monkeypatch):
    monkeypatch.setattr(settings, "detector", "dummy")
    camera = add_camera(client, "file", video)
    url = open_match(client, camera)
    ok(client.post(f"{url}/ready"))
    ok(client.post(f"{url}/go"))
    client.post("/api/transport", json={"action": "play"})
    match = wait_for(lambda: (m := ok(client.get(url)))["events"] and m)
    event = match["events"][0]
    assert (event["type"], event["source"], event["model_version"]) == ("test", "detector", "dummy-1")
    assert event["t"] == pytest.approx(2.0, abs=0.2)
    time.sleep(0.5)
    assert len(ok(client.get(url))["events"]) == 1


def test_webhook(client, video, monkeypatch):
    received = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    camera = add_camera(client, "file", video)
    monkeypatch.setattr(settings, "webhook_url", f"http://127.0.0.1:{server.server_port}/")
    url = open_match(client, camera, scoreboard_id="M-7")
    ok(client.post(f"{url}/finish", json={"reason": "forfeit", "winner": "left"}))
    wait_for(lambda: ok(client.get(url))["webhook_status"] == "sent")
    assert (received[0]["scoreboard_id"], received[0]["winner"]) == ("M-7", "left")
    server.shutdown()
    server.server_close()

    monkeypatch.setattr("app.match.webhook.time.sleep", lambda _: None)
    url = open_match(client, camera)
    match = ok(client.post(f"{url}/finish", json={"reason": "forfeit", "winner": "left"}))
    assert match["state"] == "finished"
    wait_for(lambda: ok(client.get(url))["webhook_status"] == "failed", 30)


def test_camera_rules(client, video):
    bad = {"name": "X", "kind": "file", "source": "missing.mp4"}
    assert client.post("/api/cameras", json=bad).status_code == 422
    ids = [add_camera(client, "file", video, f"Video {i}") for i in range(4)]
    assert client.post("/api/cameras", json={**bad, "source": str(video)}).status_code == 409
    url = open_match(client, ids[0])
    assert client.patch(f"/api/cameras/{ids[0]}", json={"enabled": False}).status_code == 409
    ok(client.patch(f"/api/cameras/{ids[1]}", json={"enabled": False}))
    ok(client.post(f"{url}/finish", json={"reason": "no_result"}))
    assert client.delete(f"/api/cameras/{ids[0]}").status_code == 409  # it has a recorded match
    assert client.delete(f"/api/cameras/{ids[1]}").status_code == 204


def test_calibration(client, video):
    camera = add_camera(client, "file", video)
    quad = [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2]]
    marks = {"pin_pad_near": quad, "pin_pad_far": quad, "elbow_pad_left": quad, "elbow_pad_right": quad,
             "peg_near": [0.3, 0.3], "peg_far": [0.6, 0.3], "centre_line": [[0.5, 0], [0.5, 1]]}
    assert ok(client.patch(f"/api/cameras/{camera}", json={"calibration": marks}))["calibration"] == marks
    marks["elbow_pad_left"] = None  # behind the near pin pad
    assert ok(client.patch(f"/api/cameras/{camera}", json={"calibration": marks}))["calibration"] == marks
    marks["peg_near"] = [1.3, 0.3]
    assert client.patch(f"/api/cameras/{camera}", json={"calibration": marks}).status_code == 422


def test_live_updates_and_origin(client, video):
    with client.websocket_connect("/api/live") as ws:
        assert ws.receive_json()["type"] == "tick"
        add_camera(client, "file", video)
        wait_for(lambda: ws.receive_json()["type"] == "cameras")
    assert client.post("/api/transport", json={"action": "play"}, headers={"Origin": "http://evil.example"}).status_code == 403


def test_event_time_is_the_moment_of_the_press(client, monkeypatch):
    """A slow online database must not move the event."""
    camera = add_camera(client)
    url = open_match(client, camera)
    ok(client.post(f"{url}/ready"))
    service = client.app.state.matches
    get = service._get
    monkeypatch.setattr(service, "_get", lambda *args: (time.sleep(0.5), get(*args))[1])
    before = service.now()
    assert ok(client.post(f"{url}/go"))["go_t"] == pytest.approx(before, abs=0.2)
    before = service.now()
    event = ok(client.post(f"{url}/events", json={"type": "foul", "side": "left"}))["events"][0]
    assert event["t"] == pytest.approx(before, abs=0.2)


def test_database_away(client, monkeypatch):
    from sqlalchemy.exc import OperationalError
    camera = add_camera(client)
    url = open_match(client, camera)
    ok(client.post(f"{url}/ready"))
    service = client.app.state.matches

    def away(*_):
        raise OperationalError("SELECT 1", {}, Exception("connection lost"))

    with monkeypatch.context() as patch:
        patch.setattr(service, "_get", away)
        response = client.post(f"{url}/go")
        assert response.status_code == 503 and "database" in response.json()["detail"]
        patch.setattr("app.main.cameras_changed", away)
        FakeCamera.lost.set()
        time.sleep(0.3)
        FakeCamera.lost.clear()
    assert ok(client.post(f"{url}/go"))["state"] == "live"  # nothing was half done
    worker = client.app.state.cameras.workers[camera]
    wait_for(lambda: worker.status == "ok")
