"""The hub: a themed gallery for picture and video results, with a big preview and favourites."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QTimer, Qt, QSize, pyqtSignal
from PyQt6.QtGui import (QColor, QGuiApplication, QKeySequence, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap, QRadialGradient, QShortcut)
from PyQt6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QFrame, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem,
    QPushButton, QStackedLayout, QVBoxLayout, QWidget,
)

from .. import favourites, thumbcache
from .. import theme as _theme
from ..config import line
from ..util import clamp
from .search import http_get
from .style import build_style
from .widgets import CardData, CardDelegate, PreviewPane, tint

SHADOW = 22
RADIUS = 22
SKELETONS = 8
THUMB_CACHE_MAX = 240


class HubPanel(QWidget):
    thumb_ready = pyqtSignal(int, int, bytes)
    preview_ready = pyqtSignal(int, int, bytes)
    copy_ready = pyqtSignal(int, bool, bytes)

    def __init__(self, nox):
        super().__init__()
        self.nox = nox
        self.items = []
        self.cards = []
        self.mode = "results"          # "results" or "favs"
        self.kind = "images"
        self.query = ""
        self.last_results = None
        self.page = 1
        self.index = -1
        self.gen = 0
        self.loading = False
        self.previews = {}
        self.thumb_cache = {}
        self.copy_cbs = {}
        self.copy_seq = 0
        self.fade_until = 0.0
        self.pool = ThreadPoolExecutor(max_workers=6)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(960, 640)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW + 20, SHADOW + 16, SHADOW + 20, SHADOW + 12)
        outer.setSpacing(12)

        # ---- header
        head = QHBoxLayout()
        head.setSpacing(10)
        self.chip = QLabel("PICTURES")
        self.chip.setObjectName("chip")
        self.title = QLabel("Hub")
        self.title.setObjectName("title")
        self.count = QLabel("")
        self.count.setObjectName("count")
        head.addWidget(self.chip)
        head.addWidget(self.title)
        head.addWidget(self.count)
        head.addStretch(1)
        self.tab_results = QPushButton("Results")
        self.tab_favs = QPushButton("\u2665  Favourites")
        group = QButtonGroup(self)
        group.setExclusive(True)
        for b in (self.tab_results, self.tab_favs):
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            group.addButton(b)
            head.addWidget(b)
        self.tab_results.setChecked(True)
        close = QPushButton("\u2715")
        close.setObjectName("close")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(lambda *_: self.close_hub())
        head.addSpacing(6)
        head.addWidget(close)
        outer.addLayout(head)

        # ---- body: grid on the left, preview + buttons on the right
        body = QHBoxLayout()
        body.setSpacing(18)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setGridSize(QSize(178, 156))
        self.grid.setSpacing(0)
        self.grid.setUniformItemSizes(True)
        self.grid.setFrameShape(QFrame.Shape.NoFrame)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid.setMouseTracking(True)
        self.grid.setItemDelegate(CardDelegate(self))
        self.empty = QLabel("")
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        left = QWidget()
        left_box = QVBoxLayout(left)
        left_box.setContentsMargins(0, 0, 0, 0)
        left_box.setSpacing(8)
        stack_host = QWidget()
        self.stack = QStackedLayout(stack_host)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.empty)
        left_box.addWidget(stack_host, 1)
        self.btn_more = QPushButton("Load more results")
        self.btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_more.hide()
        left_box.addWidget(self.btn_more)
        body.addWidget(left, 1)

        side = QVBoxLayout()
        side.setSpacing(9)
        self.pane = PreviewPane()
        self.pane.setFixedSize(384, 250)
        side.addWidget(self.pane)
        self.caption = QLabel("")
        self.caption.setObjectName("caption")
        self.caption.setWordWrap(True)
        side.addWidget(self.caption)
        self.credit = QLabel("")
        self.credit.setObjectName("credit")
        self.credit.setWordWrap(True)
        side.addWidget(self.credit)
        side.addStretch(1)
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.btn_primary = QPushButton("Copy")
        self.btn_primary.setObjectName("primary")
        self.btn_fav = QPushButton("\u2665  Favourite")
        self.btn_fav.setObjectName("fav")
        self.btn_fav.setCheckable(True)
        self.btn_second = QPushButton("Save")
        self.btn_open = QPushButton("Open page")
        for b in (self.btn_primary, self.btn_fav, self.btn_second, self.btn_open):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        row1.addWidget(self.btn_primary, 1)
        row1.addWidget(self.btn_fav, 1)
        row2.addWidget(self.btn_second, 1)
        row2.addWidget(self.btn_open, 1)
        side.addLayout(row1)
        side.addLayout(row2)
        body.addLayout(side)
        outer.addLayout(body, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        outer.addWidget(self.hint)

        # ---- wiring
        self.grid.currentRowChanged.connect(self._on_row)
        self.grid.itemDoubleClicked.connect(lambda *_: self.activate())
        self.btn_primary.clicked.connect(lambda *_: self.activate())
        self.btn_fav.clicked.connect(lambda *_: self.favourite(None))
        self.btn_second.clicked.connect(lambda *_: self._second_action())
        self.btn_open.clicked.connect(lambda *_: self.open_page_selected())
        self.tab_results.clicked.connect(lambda *_: self.restore_results())
        self.btn_more.clicked.connect(lambda *_: self._more_clicked())
        self.tab_favs.clicked.connect(lambda *_: self.show_favourites(None))
        self.thumb_ready.connect(self._on_thumb)
        self.preview_ready.connect(self._on_preview)
        self.copy_ready.connect(self._on_copy_ready)

        self.anim = QTimer(self)
        self.anim.setInterval(33)
        self.anim.timeout.connect(self._on_anim)
        self.fade_anim = None

        keys = [("Escape", self.close_hub), ("Return", self.activate), ("Enter", self.activate),
                ("F", lambda: self.favourite(None)), ("Delete", lambda: self.favourite(False)),
                ("S", self.save_selected), ("C", self.copy_selected), ("O", self.open_page_selected)]
        for n in range(1, 10):
            keys.append((str(n), lambda n=n: self.select(n - 1)))
        self._shortcuts = []
        for seq, fn in keys:
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(fn)
            self._shortcuts.append(sc)

        self.apply_theme()
        self._refresh_buttons()

    # ------------------------------------------------------------ look
    def apply_theme(self):
        self.setStyleSheet(build_style(_theme.PALETTE))
        self.update()
        self.pane.update()
        self.grid.viewport().update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = _theme.PALETTE
        body = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(1, 11):
            p.setBrush(QColor(0, 0, 0, int(26 * (1 - i / 11.0))))
            p.drawRoundedRect(body.adjusted(-i * 1.7, -i * 1.2 + 5, i * 1.7, i * 1.7 + 5), RADIUS + i, RADIUS + i)
        path = QPainterPath()
        path.addRoundedRect(body, RADIUS, RADIUS)
        bg = QLinearGradient(body.topLeft(), body.bottomRight())
        bg.setColorAt(0.0, tint(pal["body_top"], 250))
        bg.setColorAt(1.0, tint(pal["body_bot"], 252))
        p.setBrush(bg)
        p.drawPath(path)
        p.save()
        p.setClipPath(path)
        glow = QRadialGradient(body.left() + 150.0, body.top() + 20.0, 420.0)
        glow.setColorAt(0.0, tint(pal["aura"], 70))
        glow.setColorAt(1.0, tint(pal["aura"], 0))
        p.setBrush(glow)
        p.drawRect(body)
        glow2 = QRadialGradient(body.right() - 60.0, body.bottom() + 20.0, 380.0)
        glow2.setColorAt(0.0, tint(pal["band"], 46))
        glow2.setColorAt(1.0, tint(pal["band"], 0))
        p.setBrush(glow2)
        p.drawRect(body)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(tint(_theme.C_OUTLINE, 200), 1.6))
        p.drawPath(path)
        p.end()

    # ------------------------------------------------------------ state
    def has_results(self):
        return bool(self.items) and not self.loading

    def current_item(self):
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    def card_at(self, row):
        return self.cards[row] if 0 <= row < len(self.cards) else None

    def kick(self, seconds=0.6):
        """Keep repainting for a moment (fades, shimmers)."""
        self.fade_until = max(self.fade_until, time.perf_counter() + seconds)
        if not self.anim.isActive():
            self.anim.start()

    def _on_anim(self):
        if not self.isVisible():
            self.anim.stop()
            return
        self.grid.viewport().update()
        self.pane.update()
        if not self.loading and time.perf_counter() > self.fade_until and not self.pane.busy:
            self.anim.stop()

    # ------------------------------------------------------------ showing things
    def _present(self):
        self.place()
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            self.fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
            self.fade_anim.setDuration(190)
            self.fade_anim.setStartValue(0.0)
            self.fade_anim.setEndValue(1.0)
            self.fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self.fade_anim.start()
        self.raise_()

    def _rebuild_grid(self):
        self.grid.blockSignals(True)
        self.grid.clear()
        for _ in self.cards:
            self.grid.addItem(QListWidgetItem(""))
        self.grid.blockSignals(False)
        self.stack.setCurrentWidget(self.grid if self.cards else self.empty)

    def _set_items(self, items):
        self.gen += 1
        self.items = list(items)
        self.previews = {}
        self.index = -1
        self.cards = [CardData(i + 1, it, favourites.is_favourite(it)) for i, it in enumerate(self.items)]
        self._rebuild_grid()
        for i, it in enumerate(self.items):
            self.pool.submit(self._fetch, self.thumb_ready, self.gen, i, it.get("thumb"), True)
        self.kick(0.9)

    def _header(self, chip, title, count):
        self.chip.setText(chip)
        self.title.setText(title)
        self.count.setText(count)

    def _hint(self):
        if self.loading:
            self.hint.setText("Searching...")
        elif self.mode == "favs":
            self.hint.setText("Say  second \u00b7 next \u00b7 play \u00b7 copy \u00b7 remove from favourites \u00b7 close"
                              "      Keys: arrows, Enter, Delete, Esc")
        elif self.kind == "videos":
            self.hint.setText("Say  second \u00b7 next \u00b7 play \u00b7 favourite \u00b7 open in browser \u00b7 close"
                              "      Keys: arrows, Enter, F, Esc")
        else:
            self.hint.setText("Say  second \u00b7 next \u00b7 copy \u00b7 save \u00b7 favourite \u00b7 more results \u00b7 close"
                              "      Keys: arrows, Enter, F, S, Esc")

    def show_loading(self, kind, query):
        self.gen += 1
        self.loading = True
        self.mode, self.kind, self.query = "results", kind, query
        self.items, self.previews, self.index = [], {}, -1
        self.cards = [CardData(i + 1, loading=True) for i in range(SKELETONS)]
        self._rebuild_grid()
        self._header("PICTURES" if kind == "images" else "VIDEOS", query, "searching...")
        self.caption.setText("Looking for %s..." % query)
        self.credit.setText("")
        self.pane.clear()
        self.pane.show_loading()
        self.tab_results.setChecked(True)
        self.btn_more.hide()
        self._refresh_buttons()
        self._hint()
        self._present()
        self.kick(1.0)

    def cancel_loading(self):
        if self.loading:
            self.loading = False
            if not self.items:
                self.hide()
                self.anim.stop()

    def show_results(self, kind, query, items):
        self.loading = False
        self.mode, self.kind, self.query = "results", kind, query
        self.last_results = (kind, query, list(items))
        self.page = 1
        self._set_items(items)
        self.empty.setText("Nothing here yet.")
        self._header("PICTURES" if kind == "images" else "VIDEOS", query,
                     "%d result%s" % (len(self.items), "" if len(self.items) == 1 else "s"))
        self.tab_results.setChecked(True)
        self._sync_more()
        self._hint()
        self._present()
        self.select(0)

    def _more_clicked(self):
        if self.mode == "favs":
            self.nox.play_favourites(False)
        else:
            self.nox.hub_more()

    def _sync_more(self):
        """The button under the grid: 'Load more results' for searches, 'Play all videos' in the favourites tab."""
        if self.loading or not self.items:
            self.btn_more.hide()
            return
        if self.mode == "favs":
            videos = sum(1 for i in self.items if i.get("kind") == "video")
            self.btn_more.setText("\u25b6  Play all %d video%s" % (videos, "" if videos == 1 else "s"))
            self.btn_more.setVisible(videos > 0)
        else:
            self.btn_more.setText("Load more results")
            self.btn_more.show()

    def set_more_loading(self, on):
        self.btn_more.setEnabled(not on)
        self.btn_more.setText("Loading more..." if on else "Load more results")

    def append_results(self, items, page):
        """Add the next page of a search under the ones already shown. Returns how many were new."""
        have = {favourites.item_key(i) for i in self.items}
        fresh = [i for i in items if favourites.item_key(i) not in have]
        self.page = page
        self.set_more_loading(False)
        if not fresh:
            return 0
        start = len(self.items)
        self.items.extend(fresh)
        for k, it in enumerate(fresh):
            self.cards.append(CardData(start + k + 1, it, favourites.is_favourite(it)))
            self.grid.addItem(QListWidgetItem(""))
            self.pool.submit(self._fetch, self.thumb_ready, self.gen, start + k, it.get("thumb"), True)
        self.last_results = (self.kind, self.query, list(self.items))
        self.count.setText("%d results" % len(self.items))
        self.stack.setCurrentWidget(self.grid)
        item = self.grid.item(start)
        if item is not None:
            self.grid.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtTop)
        self.kick(0.9)
        return len(fresh)

    def restore_results(self):
        if self.mode == "results":
            return
        if not self.last_results:
            self.tab_favs.setChecked(True)
            return
        kind, query, items = self.last_results
        self.show_results(kind, query, items)

    def show_favourites(self, kind=None):
        self.loading = False
        items = favourites.load()
        if kind == "images":
            items = [i for i in items if i.get("kind") != "video"]
        elif kind == "videos":
            items = [i for i in items if i.get("kind") == "video"]
        self.mode, self.kind = "favs", ("videos" if kind == "videos" else "images")
        self.query = {"images": "Saved pictures", "videos": "Saved videos"}.get(kind, "Your favourites")
        self._set_items(items)
        self.empty.setText("No favourites yet.\nSay \u201csave this to favourites\u201d while a picture or video "
                           "is selected.")
        self._header("FAVOURITES", self.query, "%d saved" % len(self.items))
        self.tab_favs.setChecked(True)
        self._sync_more()
        self._hint()
        self._present()
        if self.items:
            self.select(0)
        else:
            self.pane.clear()
            self.caption.setText("")
            self.credit.setText("")
            self._refresh_buttons()

    # ------------------------------------------------------------ pictures arriving
    def _fetch(self, signal, gen, index, url, is_thumb=False):
        if not url:
            return
        try:
            data = self.thumb_cache.get(url) if is_thumb else None
            if data is None and is_thumb:
                data = thumbcache.get(url)
            if data is None:
                data = http_get(url)
                if is_thumb:
                    thumbcache.put(url, data)
            if is_thumb:
                if len(self.thumb_cache) >= THUMB_CACHE_MAX:
                    self.thumb_cache.pop(next(iter(self.thumb_cache)), None)
                self.thumb_cache[url] = data
            signal.emit(gen, index, data)
        except Exception as exc:
            print("[Nox] picture download failed:", exc)

    def _on_thumb(self, gen, index, data):
        if gen != self.gen or not (0 <= index < len(self.cards)):
            return
        pm = QPixmap()
        if not pm.loadFromData(data):
            return
        card = self.cards[index]
        card.pm = pm
        card.loaded_at = time.perf_counter()
        self.kick(0.5)
        if index == self.index and (self.gen, self.index) not in self.previews and self.pane.cur is None:
            self.pane.show_pixmap(pm)

    def _on_preview(self, gen, index, data):
        self.previews[(gen, index)] = data
        if gen == self.gen and index == self.index:
            self._show_full(data)

    def _show_full(self, data):
        pm = QPixmap()
        if pm.loadFromData(data):
            self.pane.show_pixmap(pm)
        self.pane.busy = False
        self.kick(0.5)

    # ------------------------------------------------------------ selection
    def _on_row(self, row):
        if not (0 <= row < len(self.items)):
            return
        self.index = row
        self._update_detail()
        data = self.previews.get((self.gen, row))
        card = self.cards[row]
        if data is not None:
            self._show_full(data)
            return
        if card.pm is not None:
            self.pane.show_pixmap(card.pm)       # instant low-res placeholder
        else:
            self.pane.show_loading()
        self.pane.busy = True
        self.kick(0.5)
        it = self.items[row]
        self.pool.submit(self._fetch, self.preview_ready, self.gen, row, it.get("full") or it.get("thumb"))

    def _update_detail(self):
        it = self.current_item()
        if not it:
            return
        card = self.cards[self.index]
        self.caption.setText("%d. %s" % (card.number, it.get("title") or ""))
        self.credit.setText(" \u00b7 ".join(x for x in (it.get("credit"), it.get("extra")) if x))
        self.pane.set_overlay(card.kind, card.extra, card.fav)
        self._refresh_buttons()

    def _refresh_buttons(self):
        it = self.current_item()
        have = it is not None
        video = bool(it) and it.get("kind") == "video"
        self.btn_primary.setText("\u25b6  Play" if video else "Copy")
        self.btn_second.setText("Copy link" if video else "Save")
        self.btn_open.setText("Open in browser" if video else "Open page")
        fav = bool(have and self.cards[self.index].fav)
        self.btn_fav.blockSignals(True)
        self.btn_fav.setChecked(fav)
        self.btn_fav.blockSignals(False)
        self.btn_fav.setText("\u2665  Favourited" if fav else "\u2665  Favourite")
        for b in (self.btn_primary, self.btn_fav, self.btn_second, self.btn_open):
            b.setEnabled(have)

    def select(self, index):
        if not self.items:
            return False
        idx = int(clamp(index, 0, len(self.items) - 1))
        prev = self.grid.currentRow()
        self.grid.setCurrentRow(idx)
        if prev == idx:
            self._on_row(idx)
        item = self.grid.item(idx)
        if item is not None:
            self.grid.scrollToItem(item)
        return True

    def move_by(self, step):
        return self.select(self.index + step)

    def pick(self, n):
        if not self.items:
            return False
        idx = len(self.items) - 1 if n == -1 else n - 1
        if not 0 <= idx < len(self.items):
            self.nox.queue_say(line("Only %d results, {t}." % len(self.items)), force=True)
            return True
        self.select(idx)
        self.raise_()
        if self.items[idx].get("kind") == "video":
            self.play_selected()
        else:
            self.nox.queue_say(line("#%d, {t}." % (idx + 1)), force=True)
        return True

    # ------------------------------------------------------------ actions
    def activate(self):
        it = self.current_item()
        if not it:
            return
        if it.get("kind") == "video":
            self.play_selected()
        else:
            self.copy_selected()

    def _second_action(self):
        it = self.current_item()
        if not it:
            return
        if it.get("kind") == "video":
            self.copy_selected()
        else:
            self.save_selected()

    def copy_current(self, done=None):
        """Put the selected item on the clipboard (a link for videos). done(ok) runs on the UI thread afterwards."""
        it = self.current_item()
        if not it:
            if done:
                done(False)
            return
        if it.get("kind") == "video":
            ok = bool(it.get("page"))
            if ok:
                QGuiApplication.clipboard().setText(it["page"])
            if done:
                done(ok)
            return
        data = self.previews.get((self.gen, self.index))
        if data and self._put_image(data):
            if done:
                done(True)
            return
        self.copy_seq += 1
        token = self.copy_seq
        self.copy_cbs[token] = done
        url = it.get("full") or it.get("thumb")
        gen, idx = self.gen, self.index

        def work():
            try:
                raw = http_get(url)
                self.previews[(gen, idx)] = raw
                self.copy_ready.emit(token, True, raw)
            except Exception as exc:
                print("[Nox] copy failed:", exc)
                self.copy_ready.emit(token, False, b"")
        threading.Thread(target=work, daemon=True).start()

    def _put_image(self, data):
        pm = QPixmap()
        if pm.loadFromData(data):
            QGuiApplication.clipboard().setPixmap(pm)
            return True
        return False

    def _on_copy_ready(self, token, ok, data):
        done = self.copy_cbs.pop(token, None)
        if ok:
            ok = self._put_image(data)
        if done:
            done(ok)

    def copy_selected(self):
        it = self.current_item()
        video = bool(it) and it.get("kind") == "video"

        def say(ok):
            text = ("Link copied, {t}." if video else "Copied, {t}.") if ok else "Copy failed, {t}."
            self.nox.queue_say(line(text), force=True)
        self.copy_current(say)

    def play_selected(self):
        it = self.current_item()
        if it and it.get("kind") == "video":
            self.nox.queue_say(line("Playing #%d, {t}." % (self.index + 1)), force=True)
            self.nox.play_video(it)
            if self.nox.hub_should_close("play"):
                self.close_hub()

    def open_page_selected(self):
        it = self.current_item()
        if it and it.get("page"):
            self.nox.open_url(it["page"])
            if self.nox.hub_should_close("open"):
                self.close_hub()

    def save_selected(self):
        it = self.current_item()
        if it and it.get("kind") != "video":
            self.nox.save_image(it)

    def favourite(self, on=None, quiet=False):
        """on=True adds, on=False removes, None flips. Returns "added", "removed", "exists", "missing" or None.
        Unless quiet, Nox says what happened."""
        it = self.current_item()
        if not it:
            return None
        was = favourites.is_favourite(it)
        if on is True and was:
            state = "exists"
        elif on is False and not was:
            state = "missing"
        else:
            state = "added" if favourites.toggle(it) else "removed"
        if state in ("added", "removed"):
            card = self.cards[self.index]
            card.fav = state == "added"
            self.pane.set_overlay(card.kind, card.extra, card.fav)
            self.grid.viewport().update()
        self._refresh_buttons()
        if not quiet:
            text = {"added": "Added to favourites, {t}.", "removed": "Removed from favourites, {t}.",
                    "exists": "Already a favourite, {t}.", "missing": "Not a favourite, {t}."}[state]
            self.nox.queue_say(line(text), force=True)
            if self.mode == "favs" and state == "removed":
                self._drop_current()
        return state

    def refresh_favs(self):
        """Re-read which items are favourites (after an undo, say)."""
        for c in self.cards:
            c.fav = favourites.is_favourite(c.item)
        it = self.current_item()
        if it is not None:
            self.pane.set_overlay(self.cards[self.index].kind, self.cards[self.index].extra, self.cards[self.index].fav)
        self._refresh_buttons()
        self.grid.viewport().update()

    def purge_unfavourited(self):
        """In the favourites tab, drop cards whose favourite was removed (after a multi-step command)."""
        if self.mode != "favs" or not self.items:
            return
        keep = [i for i, c in enumerate(self.cards) if favourites.is_favourite(c.item)]
        if len(keep) == len(self.cards):
            return
        cur = self.index
        self.items = [self.items[i] for i in keep]
        self.cards = [self.cards[i] for i in keep]
        for n, c in enumerate(self.cards):
            c.number = n + 1
        self.previews = {}
        self.index = -1
        self._rebuild_grid()
        self.count.setText("%d saved" % len(self.items))
        if self.items:
            self.select(min(cur, len(self.items) - 1))
        else:
            self.pane.clear()
            self.caption.setText("")
            self.credit.setText("")
            self._refresh_buttons()

    def snapshot(self):
        """What is on screen right now, so closing the hub can be undone."""
        return {"mode": self.mode, "kind": self.kind, "query": self.query,
                "items": [dict(i) for i in self.items], "index": self.index}

    def restore_snapshot(self, snap):
        if not snap or not snap.get("items"):
            return False
        if snap["mode"] == "favs":
            self.show_favourites(None)
        else:
            self.show_results(snap["kind"], snap["query"], snap["items"])
        if 0 <= snap.get("index", -1) < len(self.items):
            self.select(snap["index"])
        return True

    def _drop_current(self):
        """In the favourites tab, a removed item leaves the grid."""
        idx = self.index
        if not (0 <= idx < len(self.items)):
            return
        del self.items[idx]
        del self.cards[idx]
        self.previews = {}
        for n, c in enumerate(self.cards):
            c.number = n + 1
        self.index = -1
        self._rebuild_grid()
        self.count.setText("%d saved" % len(self.items))
        if self.items:
            self.select(min(idx, len(self.items) - 1))
        else:
            self.pane.clear()
            self.caption.setText("")
            self.credit.setText("")
            self._refresh_buttons()

    def close_hub(self):
        self.hide()
        self.anim.stop()
        self.gen += 1
        self.loading = False
        self.nox.on_hub_closed()

    # ------------------------------------------------------------ placement
    def place(self):
        n = self.nox
        s = n.scale_f
        cx, _ = n.sprite_center()
        w, h = float(self.width()), float(self.height())
        scr = QGuiApplication.primaryScreen().availableGeometry()
        left, top, right, bottom = (float(scr.left()), float(scr.top()), float(scr.right()), float(scr.bottom()))
        x = cx - 100 * s - w - 8
        if x < left + 4:
            x = clamp((left + right) / 2 - w / 2, left, max(left, right - w))
        y = clamp(float(n.y()) + n.H - h - 60, top, max(top, bottom - h))
        if abs(x - float(self.x())) >= 1 or abs(y - float(self.y())) >= 1:
            self.move(int(x), int(y))
