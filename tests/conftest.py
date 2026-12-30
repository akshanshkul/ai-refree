import os
import tempfile
from pathlib import Path

# Before the app is imported, so that tests never touch real data.
os.environ.update(DATA_DIR=tempfile.mkdtemp(), VIDEO_DIR=tempfile.mkdtemp(), IMAGE_DIR=tempfile.mkdtemp(),
                  DETECTOR="none", WEBHOOK_URL="")
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{os.environ['DATA_DIR']}/test.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.cameras import manager  # noqa: E402
from app.recording.video_writer import VideoWriter  # noqa: E402
from tests.helpers import FPS, FakeCamera, numbered_frame  # noqa: E402


@pytest.fixture(scope="session")
def video(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("video") / "numbered.mp4"
    writer = VideoWriter(path, crf=18)
    for i in range(20 * FPS):
        writer.write(i / FPS, numbered_frame(i))
    writer.close()
    return path


@pytest.fixture
def client(monkeypatch):
    FakeCamera.lost.clear()
    monkeypatch.setitem(manager.LIVE_SOURCES, "usb", FakeCamera)
    from app.db.models import Base
    from app.db.session import Session, init_db
    from app.main import app
    init_db()
    Base.metadata.drop_all(Session.kw["bind"])
    with TestClient(app) as client:
        yield client
