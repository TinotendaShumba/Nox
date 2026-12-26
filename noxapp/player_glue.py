"""Glue between Nox and the video player."""

import random

from . import favourites
from .config import conf, line


class PlayerMixin:
    """Playing videos in the player window (or the browser when the player is off or unavailable)."""

    def ensure_player(self):
        if self.player is None:
            try:
                from .player.window import PlayerWindow
                self.player = PlayerWindow(self)
            except Exception as exc:
                print("[Nox] the video player isn't available:", exc)
                self.player = False
        return self.player or None

    def player_active(self):
        p = self.player
        return bool(p) and bool(p.isVisible())

    def open_in_browser(self, item):
        if item and item.get("page"):
            self.open_url(item["page"])

    def play_video(self, item):
        """Play one video; the other videos in the hub become the queue, so "next video" works."""
        videos = [i for i in (self.hub.items if self.hub else []) if i.get("kind") == "video"]
        if item not in videos:
            videos = [item]
        return self.play_queue(videos, videos.index(item))

    def play_queue(self, items, index=0):
        items = [i for i in items if i.get("page")]
        if not items:
            return False
        index = max(0, min(index, len(items) - 1))
        if str(conf("hub", "player") or "auto").lower() == "off":
            self.open_in_browser(items[index])
            return True
        player = self.ensure_player()
        if player is None:
            self.open_in_browser(items[index])
            self.queue_say(line("The video player isn't available, so I opened it in your browser, {t}."), force=True)
            return True
        player.play_queue(items, index)
        return True

    def play_favourites(self, shuffle=False):
        videos = [i for i in favourites.load() if i.get("kind") == "video"]
        if not videos:
            self.queue_say(line("No favourite videos yet, {t}."), force=True)
            return True
        if shuffle:
            random.shuffle(videos)
        if self.hub_visible():
            self.hub.close_hub()
        return self.play_queue(videos, 0)

    def player_cmd(self, action, value=None):
        """Voice/key control of the player: pause, resume, seek_by, volume_set, mini, next ..."""
        p = self.player
        fn = getattr(p, "cmd_" + action, None) if p else None
        if fn is None:
            return False
        fn() if value is None else fn(value)
        return True

    def on_player_closed(self):
        pass
