from time import monotonic


class SoundRateLimiter:
    def __init__(self, intervals=None):
        self.intervals = dict(intervals or {})
        self.last_played = {}

    def allow(self, name, now=None):
        current = monotonic() if now is None else float(now)
        interval = max(0.0, float(self.intervals.get(name, 0.0)))
        previous = self.last_played.get(name)
        if previous is not None and current - previous < interval:
            return False
        self.last_played[name] = current
        return True
