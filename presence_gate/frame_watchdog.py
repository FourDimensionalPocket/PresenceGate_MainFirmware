"""Monotonic next-frame response deadline, independent of Qt and GPIO."""
class FrameWatchdog:
    TIMEOUT = 5.0

    def __init__(self):
        self.clear()

    @property
    def pending(self):
        return self.deadline is not None

    def clear(self):
        self.generation = None
        self.deadline = None

    def request(self, generation, now):
        # A duplicate send must not extend an outstanding request.
        if not self.pending or self.generation != generation:
            self.generation = generation
            self.deadline = now + self.TIMEOUT
        return self.deadline

    def expired(self, now):
        return self.pending and now >= self.deadline

    def acknowledge(self, generation, received_at):
        if not self.pending or generation != self.generation or self.expired(received_at):
            return False
        self.clear()
        return True
