"""The list of videos the player is working through."""

import random


class PlayQueue:
    def __init__(self, items=None, index=0):
        self.items = list(items or [])
        self.index = max(0, min(index, len(self.items) - 1)) if self.items else 0

    def current(self):
        return self.items[self.index] if self.items else None

    def has_next(self):
        return self.index + 1 < len(self.items)

    def has_prev(self):
        return self.index > 0

    def next(self):
        if self.has_next():
            self.index += 1
            return self.current()
        return None

    def prev(self):
        if self.has_prev():
            self.index -= 1
            return self.current()
        return None

    def shuffle(self):
        """Mix up what's left, keeping the current video first."""
        cur = self.current()
        rest = [i for n, i in enumerate(self.items) if n != self.index]
        random.shuffle(rest)
        self.items = ([cur] if cur else []) + rest
        self.index = 0

    def text(self):
        return "%d / %d" % (self.index + 1, len(self.items)) if len(self.items) > 1 else ""
