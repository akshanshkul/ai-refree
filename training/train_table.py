"""Trains the table finder on your labels. Start it with scripts/train.sh or scripts/train.ps1.

The result goes to models/table.onnx. Restart the app to use it.
"""
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from training.table_data import build, check  # noqa: E402

FEWEST = 30


def main() -> None:
    import torch
    from ultralytics import YOLO

    parser = argparse.ArgumentParser(description="Train the table finder")
    parser.add_argument("--rounds", type=int, default=200, help="most times to go through the pictures (200)")
    parser.add_argument("--model", default="yolo26n-pose.pt", help="yolo26s-pose.pt is slower and often better")
    parser.add_argument("--size", type=int, default=640, help="picture size (640)")
    parser.add_argument("--batch", type=int, default=0, help="pictures at once. Lower it if memory runs out")
    args = parser.parse_args()

    work = settings.data_dir / "training"
    train, val = build(settings.image_dir, work / "set")
    if train + val < FEWEST or not val:
        sys.exit(f"Only {train + val} labelled pictures. Label at least {FEWEST} from different matches first, better 135.")
    gpu = torch.cuda.is_available()
    print(f"\n{train} pictures to learn from, {val} from other matches to check with.")
    print(f"Training on {torch.cuda.get_device_name(0) if gpu else 'the processor. This is slow, expect some hours'}.\n")

    weights = work / args.model  # downloaded once
    weights.parent.mkdir(parents=True, exist_ok=True)
    model = YOLO(str(weights))
    batch = args.batch or (8 if gpu else 4)
    while True:
        try:
            model.train(
                data=str(work / "set" / "data.yaml"), epochs=args.rounds, patience=50, imgsz=args.size, batch=batch,
                device=0 if gpu else "cpu", project=str(work), name="run", exist_ok=True, workers=2, seed=0,
                degrees=8, scale=0.5, translate=0.15, hsv_v=0.5, fliplr=0, mosaic=0.5, close_mosaic=20, verbose=False,
            )
            break
        except torch.cuda.OutOfMemoryError:
            if batch <= 1:
                raise
            batch //= 2
            print(f"\nThe graphics card ran out of memory. Starting again with {batch} pictures at once.\n")
            torch.cuda.empty_cache()
            model = YOLO(str(weights))

    exported = YOLO(str(work / "run" / "weights" / "best.pt")).export(format="onnx", imgsz=640, simplify=True, device="cpu")
    from app.vision.table import MODEL, TableFinder

    shutil.copyfile(exported, MODEL)
    pictures = work / "check"
    results = check(settings.image_dir, TableFinder(MODEL).find, pictures, work / "set" / "images" / "val")
    print(f"\nChecked on {val} pictures from matches it has never seen:\n")
    print(f"{'Part':<18}{'Visible':>9}{'Found':>8}{'Off by':>9}{'Invented':>10}")
    for part, row in results.items():
        off = f"{100 * sorted(row['off'])[len(row['off']) // 2]:.0f}%" if row["off"] else "-"
        found = f"{100 * row['found'] / row['visible']:.0f}%" if row["visible"] else "-"
        print(f"{part.replace('_', ' '):<18}{row['visible']:>9}{found:>8}{off:>9}{row['invented']:>10}")
    print("\nOff by: usual distance from your mark, as a share of the table's size. Under 5% is good."
          "\nInvented: pictures where it marked this part, but you said it is not visible.")
    print(f"\nLook at the pictures in {pictures}. Green dots are yours, the shapes are the app's.")
    print("Restart the app to use the new table finder.")


if __name__ == "__main__":
    main()
