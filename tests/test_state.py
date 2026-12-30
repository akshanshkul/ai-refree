import pytest

from app.match.state import NotAllowed, next_state, tally


def test_normal_match():
    state = "idle"
    for action, expected in [("setup", "setup"), ("ready", "ready"), ("go", "live"), ("stop", "paused"),
                             ("ready", "ready"), ("go", "live"), ("finish", "finished")]:
        state = next_state(state, action)
        assert state == expected


@pytest.mark.parametrize("state,action", [
    ("idle", "go"), ("setup", "go"), ("live", "ready"), ("live", "go"), ("paused", "go"),
    ("finished", "ready"), ("finished", "finish"),
])
def test_moves_that_are_not_allowed(state, action):
    with pytest.raises(NotAllowed):
        next_state(state, action)


def call(type, side="left"):
    return {"type": type, "side": side}


def test_two_warnings_make_a_foul():
    result = tally([call("warning"), call("warning"), call("warning")])
    assert result["left"] == {"warnings": 1, "fouls": 1, "lost_on_fouls": False}
    assert result["right"]["fouls"] == 0


def test_two_fouls_lose():
    assert tally([call("foul"), call("warning"), call("warning")])["left"]["lost_on_fouls"]
    assert not tally([call("foul"), call("foul", "right")])["left"]["lost_on_fouls"]


def test_what_was_seen_does_not_count_as_a_call():
    assert tally([call("elbow"), call("shoulder")])["left"]["fouls"] == 0
