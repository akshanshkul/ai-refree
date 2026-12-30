"""Match states and the moves allowed between them. No I/O in here."""

TRANSITIONS: dict[str, dict[str, str]] = {
    "idle": {"setup": "setup"},
    "setup": {"ready": "ready", "finish": "finished"},
    "ready": {"go": "live", "stop": "paused", "finish": "finished"},
    "live": {"stop": "paused", "finish": "finished"},
    "paused": {"ready": "ready", "finish": "finished"},
    "finished": {},
}

# The side of an event is who did it. For a pin that is the winner,
# for everything else the competitor at fault.
EVENT_TYPES = {
    "pin": "Pin",
    "false_start": "False start",
    "elbow": "Elbow off pad",
    "shoulder": "Shoulder over centre",
    "peg": "Hand off peg",
    "slip": "Slip-out",
    "warning": "Warning",
    "foul": "Foul",
    "test": "Test alert",
}

# 2023 WAF rules: two warnings make a foul, two fouls lose the match.
WARNINGS_PER_FOUL = 2
FOULS_TO_LOSE = 2


class NotAllowed(Exception):
    pass


def next_state(state: str, action: str) -> str:
    try:
        return TRANSITIONS[state][action]
    except KeyError:
        raise NotAllowed(f"Cannot {action} while the match is {state}") from None


def tally(events: list[dict]) -> dict:
    """Warnings and fouls per side. `events` are dicts with type and side."""
    result = {}
    for side in ("left", "right"):
        warnings = sum(e["type"] == "warning" and e["side"] == side for e in events)
        fouls = sum(e["type"] == "foul" and e["side"] == side for e in events)
        total = fouls + warnings // WARNINGS_PER_FOUL
        result[side] = {
            "warnings": warnings % WARNINGS_PER_FOUL,
            "fouls": total,
            "lost_on_fouls": total >= FOULS_TO_LOSE,
        }
    return result
