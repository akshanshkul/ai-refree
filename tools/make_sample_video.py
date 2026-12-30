"""Draws a simple test match, so the app can be tried without real footage.

    python tools/make_sample_video.py videos/sample-match.mp4

Go is at 4.0 s, the right competitor lifts an elbow at 8.0 s and is pinned at 12.0 s.
"""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.recording.video_writer import VideoWriter  # noqa: E402

W, H, FPS, LENGTH_S = 1280, 720, 30, 16.0
GO, ELBOW, PIN = 4.0, 8.0, 12.0
BLUE, RED = (163, 79, 31), (38, 46, 190)


def draw(t: float, title: str = "TEST VIDEO") -> np.ndarray:
    img = np.full((H, W, 3), (196, 204, 200), np.uint8)
    cv2.rectangle(img, (0, 470), (W, H), (120, 128, 124), -1)
    cv2.rectangle(img, (240, 450), (1040, 500), (52, 44, 38), -1)  # table
    cv2.rectangle(img, (300, 400), (440, 450), BLUE, -1)  # pin pads
    cv2.rectangle(img, (840, 400), (980, 450), RED, -1)
    cv2.rectangle(img, (480, 436), (590, 450), BLUE, -1)  # elbow pads
    cv2.rectangle(img, (690, 436), (800, 450), RED, -1)
    # Hands start upright and go down to the right pad.
    push = 0.0 if t < GO else min(1.0, (t - GO) / (PIN - GO)) ** 2
    shake = 5 * np.sin(t * 14) if GO < t < PIN else 0
    angle = push * 1.25
    hand = (int(640 + 270 * np.sin(angle) + shake), int(400 - 180 * np.cos(angle) + 55 * push))
    lift = 26 if ELBOW <= t < ELBOW + 0.6 else 0
    for elbow, shoulder, head, colour in (
        ((535, 434), (330, 250), (300, 150), BLUE),
        ((745, 434 - lift), (950, 250), (980, 150), RED),
    ):
        cv2.line(img, shoulder, elbow, colour, 34, cv2.LINE_AA)
        cv2.line(img, elbow, hand, (150, 180, 220), 28, cv2.LINE_AA)
        cv2.circle(img, head, 58, (150, 180, 220), -1, cv2.LINE_AA)
    cv2.circle(img, hand, 32, (120, 150, 200), -1, cv2.LINE_AA)
    cv2.putText(img, f"{title}  {t:06.3f} s", (30, 50), cv2.FONT_HERSHEY_SIMPLEX, 1, (40, 40, 40), 2, cv2.LINE_AA)
    label = "GO" if GO <= t < GO + 1 else "PIN" if t >= PIN else ""
    cv2.putText(img, label, (590, 120), cv2.FONT_HERSHEY_SIMPLEX, 2, (40, 40, 40), 4, cv2.LINE_AA)
    return img


def main(path: Path) -> None:
    writer = VideoWriter(path, crf=23)
    for i in range(int(LENGTH_S * FPS)):
        writer.write(i / FPS, draw(i / FPS))
    writer.close()
    print(f"Saved {path}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("videos/sample-match.mp4"))
