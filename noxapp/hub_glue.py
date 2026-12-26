"""Glue between Nox and the picture/video hub."""

import importlib.util
import os
import re
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from PyQt6.QtCore import Qt

from . import config as _cfg
from . import favourites, usage_log
from .config import conf, line
from .hub.search import http_get


class HubMixin:
    """Glue between Nox and the picture/video hub."""

    def hub_visible(self):
        return bool(self.hub.isVisible())

    def hub_active(self):
        return bool(self.hub_visible() and self.hub.has_results())

    def show_images(self, query):
        return self._start_search("images", query)

    def show_videos(self, query):
        return self._start_search("videos", query)

    def _start_search(self, kind, query):
        if self.hub_busy:
            return False
        self.hub_busy = True
        self.set_state("thinking")
        self.hub.show_loading(kind, query)
        usage_log.note("search", query)
        self.searcher.search(kind, query)
        return True

    def _after_search(self):
        self.hub_busy = False
        self._paging = False
        if self.state == "thinking" and not self.speaking:
            self.set_state("listening" if self.chat_visible() else "idle")

    def on_search_done(self, kind, query, items, page=1):
        self._after_search()
        if page > 1:
            added = self.hub.append_results(items, page)
            if added:
                self.queue_say(line("%d more, {t}." % added), force=True)
            else:
                self.queue_say(line("That's everything I found, {t}."), force=True)
            return
        self.hub.show_results(kind, query, items)
        self.queue_say(line("%d results, {t}." % len(items)), force=True)

    def hub_more(self):
        """"More results": fetch the next page of the current search and add it below."""
        if not self.hub_active() or self.hub.mode != "results":
            self.queue_say(line("Nothing on screen yet, {t}."), force=True)
            return True
        if self.hub_busy:
            return True
        self.hub_busy = True
        self._paging = True
        self.hub.set_more_loading(True)
        self.searcher.search(self.hub.kind, self.hub.query, self.hub.page + 1)
        return True

    def hub_reopen(self):
        """"Show the results again": bring the last search back."""
        if self.hub.last_results:
            kind, query, items = self.hub.last_results
            self.hub.show_results(kind, query, items)
        else:
            self.queue_say(line("Nothing to show yet, {t}."), force=True)
        return True

    def on_search_failed(self, kind, query, why):
        self._after_search()
        if self._paging:
            self._paging = False
            self.hub.set_more_loading(False)
            if why == "empty":
                self.queue_say(line("That's everything I found, {t}."), force=True)
                return
        else:
            self.hub.cancel_loading()
        if why == "offline":
            self.queue_say(line("Offline, {t}."), force=True)
        elif why == "empty":
            self.queue_say(line("No results, {t}."), force=True)
        elif why == "nokey":
            self.notify("Install yt-dlp or add youtube_key in nox_config.json", 8.0)
        elif why == "badkey":
            self.notify("Invalid youtube_key, {t}.".replace("{t}", _cfg.USER_TITLE), 6.0)
        else:
            self.queue_say(line("Search failed, {t}."), force=True)

    def hub_pick(self, n):
        return self.hub.pick(n)

    def hub_move(self, step):
        return self.hub.move_by(step)

    def hub_copy(self):
        self.hub.copy_selected()
        return True

    def hub_close(self):
        self.hub.close_hub()

    def hub_open_page(self):
        self.hub.open_page_selected()

    def hub_save(self):
        self.hub.save_selected()

    def hub_favourite(self, on=True):
        return self.hub.favourite(on)

    def show_favourites(self, kind=None):
        if not favourites.count():
            self.queue_say(line("No favourites yet, {t}."), force=True)
            return True
        self.hub.show_favourites(kind)
        return True

    def hub_play(self):
        self.hub.play_selected()

    def on_hub_closed(self):
        pass

    def save_image(self, item, done=None):
        """Save a picture to Pictures/Nox. done(ok, path) runs on the UI thread; without it Nox says what happened."""
        url = item.get("full") or item.get("thumb")
        if not url:
            if done:
                done(False, "")
            return
        token = self.async_cb(done) if done else 0
        folder = Path.home() / "Pictures" / "Nox"
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "_", (item.get("title") or "image").lower()).strip("_")[:35] or "image"
        ext = os.path.splitext(urlparse(url).path)[1].lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp"):
            ext = ".jpg"
        dest = folder / ("%s_%s%s" % (slug, datetime.now().strftime("%H%M%S"), ext))

        def work():
            try:
                data = http_get(url)
                dest.write_bytes(data)
                if token:
                    self.async_done.emit(token, True, str(dest))
                else:
                    self.queue_say(line("Saved, {t}."), force=True)
            except Exception as exc:
                print("[Nox] could not save picture:", exc)
                if token:
                    self.async_done.emit(token, False, "")
                else:
                    self.queue_say(line("Save failed, {t}."), force=True)
        threading.Thread(target=work, daemon=True).start()
