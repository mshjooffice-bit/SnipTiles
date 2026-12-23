"""An example local detector. Unchanged pixels do not imply job completion."""

from zlib import crc32


class Stillness:
    def __init__(self, seconds: float):
        if seconds <= 0:
            raise ValueError("Use a positive duration.")
        self.seconds = seconds
        self.reset()

    def reset(self):
        self.last = None
        self.since = 0.0
        self.sent = False

    def sample(self, size, bgra, now):
        # A cheap change hint for this example. Never used by the delivery path.
        signature = (size, crc32(bgra))
        if self.last != signature:
            self.last, self.since, self.sent = signature, now, False
        elif not self.sent and now - self.since >= self.seconds:
            self.sent = True
            return "still"
        return None
