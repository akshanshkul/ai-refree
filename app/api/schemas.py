from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.labels import PARTS
from app.match.state import EVENT_TYPES

Side = Literal["left", "right"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Unit = Annotated[float, Field(ge=0, le=1)]  # share of the picture's width or height
Point = tuple[Unit, Unit]
Quad = Annotated[list[Point], Field(min_length=4, max_length=4)]
Time = Annotated[float, Field(ge=0, allow_inf_nan=False)]


def known_event_type(value: str | None) -> str | None:
    if value is not None and value not in EVENT_TYPES:
        raise ValueError("Unknown event type")
    return value


class Calibration(BaseModel):
    """Where the table parts are in the picture. None if the camera cannot see the part.

    The competitors stand left and right in the picture, and so do their elbow pads.
    The pin pads and pegs are at the other two sides: near the camera and far from it.
    """
    model_config = ConfigDict(extra="forbid")
    pin_pad_near: Quad | None
    pin_pad_far: Quad | None
    elbow_pad_left: Quad | None
    elbow_pad_right: Quad | None
    peg_near: Point | None
    peg_far: Point | None
    centre_line: Annotated[list[Point], Field(min_length=2, max_length=2)] | None


class CameraIn(BaseModel):
    name: Name
    position: Literal["front", "opposite", "overhead", "other"] = "front"
    kind: Literal["usb", "network", "file"]
    source: Annotated[str, Field(min_length=1, max_length=1000)]


class CameraPatch(BaseModel):
    name: Name | None = None
    position: Literal["front", "opposite", "overhead", "other"] | None = None
    enabled: bool | None = None
    calibration: Calibration | None = None
    go_marks: list[Time] | None = None


class MatchIn(BaseModel):
    left_name: Name
    right_name: Name
    arm: Literal["left", "right"] = "right"
    table_name: Annotated[str, Field(max_length=50)] = ""
    scoreboard_id: Annotated[str, Field(max_length=100)] = ""
    camera_ids: Annotated[list[int], Field(min_length=1, max_length=4)]
    auto_go_t: Time | None = None


class FinishIn(BaseModel):
    winner: Side | None = None
    reason: Literal["pin", "fouls", "forfeit", "no_result"]


class EventIn(BaseModel):
    type: str
    side: Side | None = None
    t: Time | None = None
    _type = field_validator("type")(known_event_type)


class ReviewIn(BaseModel):
    verdict: Literal["correct", "wrong", "unclear"]
    corrected_type: str | None = None
    corrected_side: Side | None = None
    corrected_t: Time | None = None
    note: Annotated[str, Field(max_length=2000)] = ""
    reviewer: Annotated[str, Field(max_length=100)] = ""
    _type = field_validator("corrected_type")(known_event_type)


class TransportIn(BaseModel):
    action: Literal["play", "pause", "seek", "step", "rate", "restart"]
    value: Annotated[float, Field(allow_inf_nan=False)] | None = None


class LabelIn(BaseModel):
    status: Literal["done", "skipped"]
    points: dict[str, list[Point | None]] | None = None  # None is a hidden point

    @model_validator(mode="after")
    def complete(self):
        if self.status == "skipped":
            self.points = None
        elif self.points is None or {k: len(v) for k, v in self.points.items()} != PARTS:
            raise ValueError("Mark every part, or mark it as hidden")
        elif not any(p for part in self.points.values() for p in part):
            raise ValueError("Everything is hidden. Skip this picture instead")
        return self
