"""Download jobs with live progress, speed and ETA.

Anything that downloads (voices, the Whisper model, ...) creates a job here;
the download panel (download_ui.py) shows every running job as a progress card.
Jobs can be updated from any thread.
"""

import math
import os
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal


# ---------------------------------------------------------------- formatting
def fmt_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def fmt_speed(bps):
    return "%s/s" % fmt_bytes(bps)


def fmt_eta(seconds):
    if seconds is None:
        return ""
    s = int(round(seconds))
    if s < 2:
        return "almost done"
    if s < 60:
        return "%d s left" % s
    if s < 3600:
        m, s = divmod(s, 60)
        return "%d min %02d s left" % (m, s)
    h, m = divmod(s // 60, 60)
    return "%d h %02d min left" % (h, m)


# ---------------------------------------------------------------- jobs
class DownloadJob:
    """One download. Progress is pushed with update()/advance(); the UI reads the fields."""

    def __init__(self, manager, job_id, title, total=None):
        self.manager = manager
        self.id = job_id
        self.title = title
        self.total = total or None
        self.done = 0
        self.speed = 0.0          # bytes per second, smoothed
        self.eta = None           # seconds, None while unknown
        self.state = "running"    # running / done / failed
        self.message = ""
        self.started = time.monotonic()
        self._samples = deque()
        self._last_emit = 0.0
        self._lock = threading.Lock()

    @property
    def fraction(self):
        if self.state == "done":
            return 1.0
        if not self.total:
            return None
        return max(0.0, min(1.0, self.done / float(self.total)))

    def set_total(self, total):
        with self._lock:
            self.total = total or None
        self._emit(force=True)

    def add_total(self, n):
        """For downloads made of several files: the total grows as files start."""
        with self._lock:
            self.total = (self.total or 0) + int(n)
        self._emit(force=True)

    def advance(self, n):
        with self._lock:
            done = self.done + int(n)
        self.update(done)

    def update(self, done):
        now = time.monotonic()
        with self._lock:
            self.done = int(done)
            self._samples.append((now, self.done))
            while self._samples and now - self._samples[0][0] > 3.0:
                self._samples.popleft()
            if len(self._samples) >= 2:
                t0, d0 = self._samples[0]
                if now - t0 >= 0.25:
                    raw = (self.done - d0) / (now - t0)
                    self.speed = raw if self.speed <= 0 else 0.7 * self.speed + 0.3 * raw
            if self.total and self.speed > 1:
                self.eta = max(0.0, (self.total - self.done) / self.speed)
            else:
                self.eta = None
        self._emit()

    def finish(self, ok=True, message=""):
        with self._lock:
            self.state = "done" if ok else "failed"
            self.message = message
            if ok and self.total:
                self.done = self.total
            self.eta = 0.0 if ok else None
        self.manager.changed.emit(self)
        self.manager.job_finished.emit(self)

    def _emit(self, force=False):
        now = time.monotonic()
        if force or now - self._last_emit >= 0.05:
            self._last_emit = now
            self.manager.changed.emit(self)


class DownloadManager(QObject):
    changed = pyqtSignal(object)        # a job's numbers changed
    job_started = pyqtSignal(object)
    job_finished = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self._seq = 0
        self._lock = threading.Lock()

    def begin(self, title, total=None):
        with self._lock:
            self._seq += 1
            job = DownloadJob(self, self._seq, title, total)
        self.job_started.emit(job)
        self.changed.emit(job)
        return job


MANAGER = DownloadManager()


# ---------------------------------------------------------------- helpers
def fetch_file(url, dest, title=None, headers=None, timeout=20):
    """Download url to dest (through a .part file). With a title, a progress card is shown."""
    dest = Path(dest)
    part = Path(str(dest) + ".part")
    job = MANAGER.begin(title) if title else None
    try:
        req = urllib.request.Request(url, headers=headers or {"User-Agent": "NoxDesktopCompanion/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(part, "wb") as out:
            if job:
                job.set_total(int(resp.headers.get("Content-Length") or 0))
            done = 0
            while True:
                block = resp.read(64 * 1024)
                if not block:
                    break
                out.write(block)
                done += len(block)
                if job:
                    job.update(done)
        os.replace(str(part), str(dest))
        if job:
            job.finish(True)
    except BaseException as exc:
        try:
            part.unlink()
        except OSError:
            pass
        if job:
            job.finish(False, str(exc))
        raise
    return dest


def prefetch_hf(repo_id, title, allow_patterns=None):
    """Download a Hugging Face repo into the normal cache, reporting progress to a card."""
    from huggingface_hub import snapshot_download
    from tqdm.auto import tqdm

    try:                                    # already downloaded? then there's nothing to show
        snapshot_download(repo_id, allow_patterns=allow_patterns, local_files_only=True)
        return
    except Exception:
        pass
    job = MANAGER.begin(title)

    class ByteBar(tqdm):
        def __init__(self, *args, **kwargs):
            is_bytes = kwargs.get("unit") == "B"
            total, initial = kwargs.get("total"), kwargs.get("initial") or 0
            super().__init__(*args, **kwargs)
            self._nox_bytes = is_bytes
            if is_bytes:
                if total:
                    job.add_total(total)
                if initial:
                    job.advance(initial)

        def update(self, n=1):
            result = super().update(n)
            if self._nox_bytes and n:
                job.advance(n)
            return result

    try:
        snapshot_download(repo_id, allow_patterns=allow_patterns, tqdm_class=ByteBar)
    except BaseException as exc:
        job.finish(False, str(exc))
        raise
    job.finish(True)


def run_demo_download(total_mb=64, seconds=11.0):
    """A fake download so you can see the progress card without downloading anything."""
    job = MANAGER.begin("Demo: voice pack", total=int(total_mb * 1024 * 1024))
    state = {"t": 0.0}
    timer = QTimer(MANAGER)
    step_ms = 60

    def tick():
        state["t"] += step_ms / 1000.0
        k = min(1.0, state["t"] / seconds)
        # a wobbly speed curve, slower at the start and the end
        wobble = 0.85 + 0.15 * math.sin(state["t"] * 2.3)
        eased = k * k * (3 - 2 * k)
        job.update(int(job.total * min(1.0, eased * wobble if k < 1 else 1.0)))
        if k >= 1.0:
            timer.stop()
            job.finish(True)

    timer.timeout.connect(tick)
    timer.start(step_ms)
    return True
