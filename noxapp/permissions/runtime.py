"""Application-owned permission runtime bootstrap and audit-path ownership."""

from __future__ import annotations

import os
from pathlib import Path
import threading
from dataclasses import dataclass
from PyQt6.QtCore import QObject, Qt, pyqtSignal

from .confirmation import ConfirmationManager
from .dispatcher import ActionDispatcher, ActionHandlerRegistry
from .logging import ActionLogger
from .models import SourceAuthority
from .policy import PermissionPolicy
from .registry import ActionRegistry, build_default_registry
from .qt_dispatch import DispatchCoordinator


class AuditOwnershipError(RuntimeError):
    """The process could not acquire exclusive ownership of an audit path."""


class AuditPathOwnership:
    """Hold a process-wide OS byte-range lock for one canonical audit path.

    On Windows this uses ``msvcrt.locking`` with ``LK_NBLCK`` on byte zero.
    On POSIX it uses the standard-library ``fcntl.flock`` equivalent so the
    lifecycle can be tested and run on supported development systems.
    The persistent lock file is not itself evidence of ownership.
    """

    _guard = threading.Lock()
    _owned_paths: set[str] = set()

    def __init__(self, audit_path):
        self.audit_path = Path(audit_path).expanduser().resolve(strict=False)
        self.lock_path = self.audit_path.with_name(self.audit_path.name + ".lock")
        self._key = os.path.normcase(str(self.audit_path))
        self._stream = None
        self._owned = False
        self._release_state = "UNOWNED"

    @property
    def owned(self):
        return self._owned

    def acquire(self):
        if self._owned:
            return self
        with self._guard:
            if self._key in self._owned_paths:
                raise AuditOwnershipError("audit_path_in_use")
            self._owned_paths.add(self._key)
        stream = None
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            stream = open(self.lock_path, "a+b")
            if os.name == "nt":
                import msvcrt
                stream.seek(0, os.SEEK_END)
                if stream.tell() == 0:
                    stream.write(b"\0")
                    stream.flush()
                    os.fsync(stream.fileno())
                stream.seek(0, os.SEEK_SET)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                stream.seek(0, os.SEEK_SET)
                stream.seek(0, os.SEEK_END)
                if stream.tell() == 0:
                    stream.write(b"\0")
                    stream.flush()
                    os.fsync(stream.fileno())
                stream.seek(0, os.SEEK_SET)
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._stream = stream
            self._owned = True
            self._release_state = "OWNED"
            return self
        except Exception as exc:
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
            with self._guard:
                self._owned_paths.discard(self._key)
            if isinstance(exc, AuditOwnershipError):
                raise
            raise AuditOwnershipError("audit_path_unavailable") from exc

    @property
    def release_state(self):
        """Return OWNED, RELEASED, or an explicit uncertain release state."""
        return self._release_state

    @property
    def release_uncertain(self):
        return self._release_state in {"UNLOCK_UNCERTAIN", "CLOSE_UNCERTAIN"}

    def _unlock_stream(self, stream):
        if os.name == "nt":
            import msvcrt
            stream.seek(0, os.SEEK_SET)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _close_stream(stream):
        stream.close()

    def _finish_release(self):
        self._stream = None
        self._owned = False
        self._release_state = "RELEASED"
        with self._guard:
            self._owned_paths.discard(self._key)

    def release(self):
        """Release only on positive OS unlock and stream-close evidence.

        An unlock exception is ambiguous: the OS may have changed lock state
        before reporting failure. In that case the handle and local path claim
        are retained, but ``owned`` is false and ``release_uncertain`` is true;
        the implementation does not claim the cross-process lock is still held.
        """
        if self._release_state in {"UNOWNED", "RELEASED"}:
            return
        stream = self._stream
        if stream is None:
            self._release_state = "CLOSE_UNCERTAIN"
            self._owned = False
            raise AuditOwnershipError("audit_lock_release_uncertain")
        if self._release_state == "OWNED":
            try:
                self._unlock_stream(stream)
            except Exception as exc:
                self._owned = False
                self._release_state = "UNLOCK_UNCERTAIN"
                raise AuditOwnershipError("audit_lock_release_uncertain") from exc
            self._owned = False
            self._release_state = "CLOSE_UNCERTAIN"
        if self._release_state == "UNLOCK_UNCERTAIN":
            raise AuditOwnershipError("audit_lock_release_uncertain")
        try:
            self._close_stream(stream)
        except Exception as exc:
            # A close error is only resolved if the file object positively
            # reports itself closed. Otherwise retain it and local exclusion.
            try:
                closed = bool(stream.closed)
            except Exception:
                closed = False
            if not closed:
                self._release_state = "CLOSE_UNCERTAIN"
                self._owned = False
                raise AuditOwnershipError("audit_lock_release_uncertain") from exc
        try:
            if not bool(stream.closed):
                raise AuditOwnershipError("audit_lock_release_uncertain")
        except Exception as exc:
            self._owned = False
            self._release_state = "CLOSE_UNCERTAIN"
            raise AuditOwnershipError("audit_lock_release_uncertain") from exc
        self._finish_release()


def default_audit_path():
    """Return a stable per-user audit location without changing Nox config."""
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if not local:
            raise RuntimeError("local_application_data_unavailable")
        return Path(local) / "Nox" / "permission-audit.jsonl"
    state_home = os.environ.get("XDG_STATE_HOME")
    base = Path(state_home) if state_home else Path.home() / ".local" / "state"
    return base / "nox" / "permission-audit.jsonl"


@dataclass(frozen=True)
class PermissionRuntimeStatus:
    initialized: bool
    production_action_migration_complete: bool
    legacy_actions_centrally_mediated: bool
    plugins_enabled: bool
    accepting: bool = False
    lifecycle_state: str = "INITIALIZING"


@dataclass(frozen=True)
class RuntimeCloseResult:
    ok: bool
    failures: tuple[str, ...] = ()


class PermissionRuntime(QObject):
    """Own all permission dependencies for one application lifetime.

    Only lifecycle status and close requests are exposed through the supported
    runtime API. This is an application composition boundary, not a sandbox for
    hostile Python code in the same process.
    """

    close_completed = pyqtSignal(object)
    _unresolved_construction_lock = threading.RLock()
    _unresolved_constructions = []

    def __init__(self, audit_path=None):
        super().__init__()
        self._close_lock = threading.RLock()
        self._close_result = None
        self._construction_state = "INITIALIZING"
        self._construction_failures = ()
        self._coordinator = None
        self._ownership = AuditPathOwnership(audit_path or default_audit_path()).acquire()
        self._logger = None
        self._dispatcher = None
        try:
            self._authority = SourceAuthority({"voice", "ui", "routine", "chain", "internal", "undo"})
            self._sources = {name: self._authority.issue(name)
                             for name in ("voice", "ui", "routine", "chain", "internal", "undo")}
            self._registry = build_default_registry()
            if not isinstance(self._registry, ActionRegistry):
                raise TypeError("invalid_action_registry")
            self._policy = PermissionPolicy(self._registry, self._authority)
            self._confirmations = ConfirmationManager(self._policy)
            self._logger = ActionLogger(self._ownership.audit_path)
            if not self._logger.healthy:
                raise RuntimeError("audit_history_invalid")
            self._handlers = ActionHandlerRegistry()
            self._handlers.freeze()  # No production action handlers in Stage 5.1.
            self._dispatcher = ActionDispatcher(self._registry, self._policy, self._confirmations,
                                                self._logger, self._handlers, self._authority)
            self._validate_wiring()
            self._coordinator = DispatchCoordinator(self._dispatcher, self._authority,
                                                    self._logger, self._ownership, defer_start=True)
            self._coordinator.closed_signal.connect(self._on_coordinator_closed,
                                                    Qt.ConnectionType.QueuedConnection)
            self._coordinator.start_worker()
            self._construction_state = "READY"
        except BaseException as construction_error:
            cleanup_failures = []
            # Once a QThread may have started, only its coordinator may own
            # shutdown/cleanup. Preserve the partially built runtime instead
            # of running synchronous rollback against possibly live resources.
            if (self._coordinator is not None and self._coordinator._started
                    and not self._coordinator.worker_terminated):
                cleanup_failures.append("worker_start_state_unresolved")
            dispatcher_closed = self._dispatcher is None
            if self._dispatcher is not None and not cleanup_failures:
                try:
                    failures = tuple(self._dispatcher.shutdown())
                    cleanup_failures.extend("dispatcher_" + item for item in failures)
                    dispatcher_closed = not failures
                except Exception:
                    cleanup_failures.append("dispatcher_shutdown_failed")
            logger_closed = self._logger is None
            if self._logger is not None and dispatcher_closed and not cleanup_failures:
                try:
                    self._logger.close()
                    logger_closed = self._logger.closed
                    if not logger_closed:
                        cleanup_failures.append("audit_logger_close_unconfirmed")
                except Exception:
                    cleanup_failures.append("audit_logger_close_failed")
            elif self._logger is not None and not logger_closed:
                cleanup_failures.append("audit_logger_close_not_attempted")
            if dispatcher_closed and logger_closed and not cleanup_failures:
                try:
                    self._ownership.release()
                    if self._ownership.release_state != "RELEASED":
                        cleanup_failures.append("audit_ownership_release_unconfirmed")
                except Exception:
                    cleanup_failures.append("audit_ownership_release_failed")
            elif self._ownership.release_state != "RELEASED":
                cleanup_failures.append("audit_ownership_retained_after_cleanup_failure")
            if cleanup_failures:
                self._construction_state = "FAILED_DRAINING"
                self._construction_failures = tuple(cleanup_failures)
                with self._unresolved_construction_lock:
                    if self not in self._unresolved_constructions:
                        self._unresolved_constructions.append(self)
                raise RuntimeError("permission_runtime_partial_cleanup_failed: " +
                                   ", ".join(cleanup_failures)) from construction_error
            raise

    def _validate_wiring(self):
        if not (isinstance(self._authority, SourceAuthority)
                and isinstance(self._registry, ActionRegistry)
                and isinstance(self._policy, PermissionPolicy)
                and isinstance(self._confirmations, ConfirmationManager)
                and isinstance(self._logger, ActionLogger)
                and isinstance(self._handlers, ActionHandlerRegistry)
                and isinstance(self._dispatcher, ActionDispatcher)):
            raise TypeError("permission_runtime_dependency_invalid")
        if (self._policy.registry is not self._registry
                or self._policy.authority is not self._authority
                or self._confirmations.policy is not self._policy
                or not self._handlers.frozen
                or self._handlers.action_ids):
            raise ValueError("permission_runtime_dependency_mismatch")

    def _on_coordinator_closed(self, result):
        ok, failures = result
        close_result = RuntimeCloseResult(bool(ok), tuple(failures))
        with self._close_lock:
            self._close_result = close_result
        self.close_completed.emit(close_result)

    def request_close(self):
        """Request asynchronous FIFO drain; never blocks the GUI thread."""
        coordinator = self._coordinator
        if coordinator is not None:
            coordinator.request_drain()

    def close(self):
        """Compatibility spelling for an asynchronous close request."""
        self.request_close()

    @property
    def close_result(self):
        with self._close_lock:
            return self._close_result

    @property
    def status(self):
        state = self._coordinator.snapshot().state if self._coordinator is not None else "FAILED_DRAINING"
        return PermissionRuntimeStatus(True, False, False, False,
                                       accepting=state == "ACCEPTING", lifecycle_state=state)

    @property
    def accepting(self):
        return self._coordinator is not None and self._coordinator.snapshot().accepting

    @property
    def closed(self):
        return self._coordinator is not None and self._coordinator.closed


__all__ = ["AuditOwnershipError", "AuditPathOwnership", "PermissionRuntime",
           "PermissionRuntimeStatus", "RuntimeCloseResult", "default_audit_path"]
