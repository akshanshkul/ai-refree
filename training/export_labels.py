"""Writes the checked labels to a CSV file, ready for training later.

    python -m training.export_labels labels.csv

Leaves out unclear events, test alerts and detector alerts nobody has checked.
Events marked "Did not happen" are kept with happened=0, as examples of what is not a foul or pin.
For a pin, side is the winner. Otherwise it is the competitor at fault.
Split train and test by match_id, never by clip.
"""
import csv
import sys

from sqlalchemy import select

from app.db.models import Event, Match
from app.db.session import Session, init_db
from app.match.service import final_label

COLUMNS = ["match_id", "event_id", "camera_id", "type", "side", "happened", "event_t",
           "clip", "clip_start_t", "event_in_clip_s", "source", "human_checked"]


def rows(db):
    for event in db.scalars(select(Event).join(Match).order_by(Event.match_id, Event.t)):
        label = final_label(event)
        if event.type == "test" or label["verdict"] not in ("correct", "wrong"):
            continue
        for clip in event.clips:
            if clip.status == "ready":
                yield [event.match_id, event.id, clip.camera_id, label["type"], label["side"] or "",
                       int(label["verdict"] == "correct"), round(label["t"], 3), clip.path,
                       round(clip.start_t, 3), round(label["t"] - clip.start_t, 3),
                       event.source, int(label["reviewed"])]


def main(path: str) -> None:
    init_db()
    with Session() as db, open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        count = 0
        for row in rows(db):
            writer.writerow(row)
            count += 1
    print(f"Saved {count} labels to {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "labels.csv")
