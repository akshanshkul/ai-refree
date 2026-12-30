"""Sends the result of a match to another system, such as a scoreboard."""
import json
import logging
import time
import urllib.request

log = logging.getLogger(__name__)


def post_result(url: str, payload: dict, waits: tuple[float, ...] = (0, 2, 10)) -> bool:
    body = json.dumps(payload).encode()
    for wait in waits:
        time.sleep(wait)
        try:
            request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5):
                return True
        except (OSError, ValueError) as exc:
            log.warning("Could not send the match result: %s", exc)
    return False
