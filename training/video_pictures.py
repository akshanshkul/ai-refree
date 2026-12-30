"""Takes pictures out of videos, ready for the Table labels page.

    python training/video_pictures.py videos
    python training/video_pictures.py videos/final.mp4 --every 5

Pictures go to table_images/from_videos. Near copies of the last picture are left out.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

VIDEOS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


def take(video: Path, folder: Path, every: float, most: int) -> int:
    import av

    saved, last, due = 0, None, 0.0
    with av.open(str(video)) as container:
        for frame in container.decode(video=0):
            if frame.time is None or frame.time < due:
                continue
            image = frame.to_ndarray(format="bgr24")
            small = cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (32, 18), interpolation=cv2.INTER_AREA)
            small = small.astype(np.float32)
            due = frame.time + every
            if small.std() < 8 or (last is not None and np.abs(small - last).mean() < 6):
                continue  # almost one colour, or nothing changed
            last = small
            name = folder / f"{video.stem}_{int(frame.time * 1000):08d}.jpg"
            # Not cv2.imwrite: on Windows it cannot write to folders with some letters.
            name.write_bytes(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes())
            saved += 1
            if saved == most:
                break
    return saved


def main() -> None:
    from app.config import settings

    parser = argparse.ArgumentParser(description="Take pictures out of videos for labelling")
    parser.add_argument("source", type=Path, help="a video, or a folder with videos")
    parser.add_argument("--every", type=float, default=2, help="seconds between pictures (2)")
    parser.add_argument("--most", type=int, default=30, help="most pictures from one video (30)")
    parser.add_argument("--out", type=Path, default=settings.image_dir / "from_videos")
    args = parser.parse_args()
    if not args.source.exists():
        sys.exit(f"{args.source} does not exist.")
    videos = [args.source] if args.source.is_file() else sorted(
        p for p in args.source.rglob("*") if p.suffix.lower() in VIDEOS)
    if not videos:
        sys.exit(f"No videos in {args.source}.")
    args.out.mkdir(parents=True, exist_ok=True)
    total = 0
    for video in videos:
        try:
            count = take(video, args.out, args.every, args.most)
        except Exception as exc:
            print(f"{video.name}: skipped, cannot be read ({exc})")
            continue
        total += count
        print(f"{video.name}: {count} pictures")
    print(f"{total} pictures in {args.out}. Open Table labels in the app to mark them.")


if __name__ == "__main__":
    main()
