from app.detectors.base import Detection, Detector


class DummyDetector(Detector):
    """Raises one test alert two seconds after each Go. It does not judge anything."""

    version = "dummy-1"

    def __init__(self):
        self._alerted_for: float | None = None

    def process(self, frame, t, calibration, context):
        if context.state != "live" or context.go_t is None or context.go_t == self._alerted_for:
            return []
        if t < context.go_t + 2:
            return []
        self._alerted_for = context.go_t
        return [Detection("test", None, t, confidence=0.5, visibility=1.0)]
