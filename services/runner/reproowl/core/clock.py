"""Playing time. It stands still while a person has paused the run, so a pause never eats what the test was given."""

import asyncio
import time


class Clock:
    def __init__(self):
        self.lost, self.since = 0.0, None
        self.going = asyncio.Event()
        self.going.set()

    @property
    def held(self) -> bool:
        return self.since is not None

    def now(self) -> float:
        return (self.since if self.since is not None else time.monotonic()) - self.lost

    def hold(self):
        if self.since is None:
            self.since = time.monotonic()
            self.going.clear()

    def go(self):
        if self.since is not None:
            self.lost += time.monotonic() - self.since
            self.since = None
            self.going.set()

    def forgive(self, seconds: float):
        """Time spent on something asked for in between."""
        self.lost += seconds
