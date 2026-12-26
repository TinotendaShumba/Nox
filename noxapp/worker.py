"""Run a function on a background thread and get the answer back on the UI thread."""

import threading

from PyQt6.QtCore import QObject, pyqtSignal


class Worker(QObject):
    done = pyqtSignal(int, bool, object)

    def __init__(self):
        super().__init__()
        self._seq = 0
        self._cbs = {}
        self.done.connect(self._finish)

    def run(self, fn, callback):
        """fn() runs on a thread; callback(ok, result_or_error_text) runs on the UI thread."""
        self._seq += 1
        token = self._seq
        self._cbs[token] = callback

        def go():
            try:
                self.done.emit(token, True, fn())
            except Exception as exc:
                self.done.emit(token, False, exc)
        threading.Thread(target=go, daemon=True).start()
        return token

    def _finish(self, token, ok, payload):
        cb = self._cbs.pop(token, None)
        if cb:
            cb(ok, payload)
