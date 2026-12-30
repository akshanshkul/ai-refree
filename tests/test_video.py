import shutil
import subprocess
import time

import numpy as np
import pytest

from app.cameras.base import Frame, SourceError
from app.cameras.file import VideoFile
from app.cameras.transport import Transport
from app.cameras.workers import FileWorker
from app.recording.clips import clip_window, cut_clip, make_seekable
from app.recording.recorder import Recorder
from tests.helpers import FPS, frame_number, numbered_frame, wait_for


def numbers(path):
    video = VideoFile(path)
    found = []
    while (frame := video.next()) is not None:
        found.append((frame_number(video.image(frame)), video.time_of(frame)))
    video.close()
    return found


def test_clip_window():
    assert clip_window(12.0, 5, 3) == (7.0, 15.0)
    assert clip_window(2.0, 5, 3) == (0.0, 5.0)


def test_seek_lands_on_the_exact_frame(video):
    file = VideoFile(video)
    for n in (0, 137, 138, 20, 499, 250):
        assert frame_number(file.image(file.frame_at(n / FPS))) == n
    file.close()


@pytest.mark.parametrize("event_t,first,last", [(10.0, 125, 325), (2.0, 0, 125), (19.0, 350, 499)])
def test_clip_holds_the_right_frames(video, tmp_path, event_t, first, last):
    start, duration = cut_clip(video, tmp_path / "clip.mp4", *clip_window(event_t, 5, 3))
    found = numbers(tmp_path / "clip.mp4")
    assert found[0][0] == first and found[-1][0] == last
    assert start == pytest.approx(first / FPS, abs=0.001)
    assert duration == pytest.approx((last - first + 1) / FPS, abs=0.01)
    # Each frame is at the right time inside the clip.
    assert all(t == pytest.approx((n - first) / FPS, abs=0.002) for n, t in found)


def test_clip_outside_the_video_fails(video, tmp_path):
    with pytest.raises(SourceError):
        cut_clip(video, tmp_path / "clip.mp4", 50, 58)


def test_recording_is_readable_while_it_is_written(tmp_path):
    path = tmp_path / "live.mp4"
    recorder = Recorder(path, t0=100.0, crf=23)
    for i in range(200):  # 8 seconds, first frame 0.4 s after the match opened
        recorder.push(Frame(1, i, 100.4 + i / FPS, numbered_frame(i)))
        time.sleep(0.002)
    wait_for(lambda: recorder.written_t >= 7.0)
    assert not recorder.closed.is_set()
    assert recorder.start_t == pytest.approx(0.4)
    # Match time 5.0 is 4.6 s into the file.
    start, _ = cut_clip(path, tmp_path / "clip.mp4", 5.0 - 0.4, 6.0 - 0.4)
    assert numbers(tmp_path / "clip.mp4")[0][0] == 115
    recorder.close()
    before = numbers(path)
    assert len(before) + recorder.dropped == 200
    make_seekable(path)
    assert [n for n, _ in numbers(path)] == [n for n, _ in before]


def test_gap_in_recording_keeps_the_time(tmp_path):
    """A lost camera leaves a gap. Frames after it must still be at the right time."""
    recorder = Recorder(tmp_path / "gap.mp4", t0=0.0, crf=23)
    for i in [*range(0, 20), *range(100, 120)]:
        recorder.push(Frame(1, i, i / FPS, numbered_frame(i)))
        time.sleep(0.005)
    recorder.close()
    make_seekable(tmp_path / "gap.mp4")
    assert all(t == pytest.approx(n / FPS, abs=0.002) for n, t in numbers(tmp_path / "gap.mp4"))


def test_file_playback_shows_every_frame_in_order(video):
    transport = Transport()
    worker = FileWorker(1, lambda _: None, str(video), transport)
    seen = []
    worker.listeners.append(lambda f: seen.append(f.t))
    worker.start()
    worker.opened.wait(5)
    transport.duration = worker.duration
    wait_for(lambda: seen)
    transport.set_rate(2)
    transport.seek(18)
    wait_for(lambda: seen[-1] == pytest.approx(18, abs=0.001))
    seen.clear()
    started = time.monotonic()
    transport.play()
    wait_for(lambda: not transport.playing)
    assert time.monotonic() - started == pytest.approx(1.0, abs=0.35)
    assert np.allclose(seen, np.arange(18 * FPS + 1, 20 * FPS) / FPS, atol=0.001)
    worker.stop()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("angle", [90, 180, 270])
def test_phone_video_is_turned_upright(video, tmp_path, angle):
    turned, expected = tmp_path / "turned.mp4", tmp_path / "expected.mp4"
    run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)  # noqa: E731
    run("-display_rotation", str(angle), "-i", str(video), "-c", "copy", str(turned))
    run("-i", str(turned), "-frames:v", "5", str(expected))  # ffmpeg turns it upright itself
    images = []
    for path in (turned, expected):
        file = VideoFile(path)
        images.append(file.image(file.frame_at(3 / FPS)))
        file.close()
    assert images[0].shape == images[1].shape
    assert np.abs(images[0].astype(int) - images[1]).mean() < 6
