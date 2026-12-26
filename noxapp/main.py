"""Application entry point and the single final Qt quit gate."""

import sys

from PyQt6.QtCore import QEvent, QObject, QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from .permissions.runtime import PermissionRuntime
from .widget import Nox


class ApplicationShutdownGate(QObject):
    """Coordinate participant completion before making the one final app.quit()."""

    def __init__(self, app):
        super().__init__(app if isinstance(app, QObject) else None)
        self._app = app
        self._participants = {}
        self._requested = False
        self._final_quit = False
        self._completed = set()
        self._failures = []

    @property
    def final_quit_started(self):
        return self._final_quit

    @property
    def failures(self):
        return tuple(self._failures)

    def register(self, name, request_close, completion_signal, *, already_closed=False):
        if self._requested:
            raise RuntimeError("shutdown participants must register before shutdown begins")
        if not isinstance(name, str) or not name or name in self._participants or not callable(request_close):
            raise ValueError("invalid shutdown participant")
        self._participants[name] = request_close
        completion_signal.connect(lambda result, participant=name: self._on_participant_closed(participant, result))
        if already_closed:
            self._completed.add(name)

    def request_shutdown(self):
        if self._requested:
            return
        self._requested = True
        if not self._participants:
            self._finish()
            return
        for name, request_close in tuple(self._participants.items()):
            if name in self._completed:
                continue
            try:
                request_close()
            except BaseException:
                self._failures.append(name + "_close_request_failed")
        self._maybe_finish()

    def _on_participant_closed(self, name, result):
        if name not in self._participants or name in self._completed:
            return
        self._completed.add(name)
        if getattr(result, "ok", True) is False:
            self._failures.extend(name + ":" + str(code) for code in getattr(result, "failures", ()))
        self._maybe_finish()

    def _maybe_finish(self):
        if self._requested and self._completed == set(self._participants):
            self._finish()

    def _finish(self):
        if self._final_quit:
            return
        self._final_quit = True
        self._app.quit()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Quit and not self._final_quit:
            event.accept()
            self.request_shutdown()
            return True
        return False


def _startup_error():
    try:
        QMessageBox.critical(None, "Nox could not start",
                             "Nox could not initialize its permission runtime or audit storage. "
                             "Check access to the local application data directory.")
    except Exception:
        pass


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    gate = ApplicationShutdownGate(app)
    app.installEventFilter(gate)

    try:
        runtime = PermissionRuntime()
    except Exception:
        _startup_error()
        sys.exit(1)

    gate.register("permission_runtime", runtime.request_close, runtime.close_completed,
                  already_closed=runtime.closed)
    if not runtime.accepting:
        _startup_error()
        QTimer.singleShot(0, gate.request_shutdown)
        app.exec()  # Keep the GUI event loop alive for any safely terminating late worker.
        sys.exit(1)

    try:
        nox = Nox(permission_runtime=runtime)
        nox.quit_requested.connect(gate.request_shutdown)
        nox.show()
    except Exception:
        _startup_error()
        QTimer.singleShot(0, gate.request_shutdown)
        app.exec()
        sys.exit(1)

    # aboutToQuit is deliberately not the drain trigger: by then Qt may no
    # longer deliver the queued worker-finished notification required to close.
    exit_code = app.exec()
    sys.exit(exit_code)


__all__ = ["ApplicationShutdownGate", "main"]
