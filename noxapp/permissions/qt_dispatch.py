"""Bounded serial Qt dispatch infrastructure used by PermissionRuntime.

This module is an internal scheduling boundary. It does not provide an ingress
API to widgets, and task records can contain only immutable ActionRequest data.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
import threading
import time
import uuid

from PyQt6.QtCore import QObject, QThread, QTimer, Qt, pyqtSignal

from .dispatcher import ActionDispatcher, DispatchResult
from .models import ActionRequest, SourceAuthority


QUEUE_CAPACITY = 32
STARTUP_TIMEOUT_SECONDS = 5.0
LEASE_RELEASE_MAX_ATTEMPTS = 2


class DispatchOperation(Enum):
    SUBMIT = "submit"


@dataclass(frozen=True)
class DispatchTask:
    task_id: str
    operation: DispatchOperation
    request: ActionRequest
    context_lease: object


@dataclass(frozen=True)
class TaskAdmission:
    accepted: bool
    task_id: str | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    result: DispatchResult | None
    error_code: str | None = None


@dataclass(frozen=True)
class CoordinatorSnapshot:
    state: str
    queued: int
    active: int
    accounted: int
    unresolved_leases: int
    accepting: bool
    closed: bool
    failure_codes: tuple[str, ...]


@dataclass
class _TaskRecord:
    task: DispatchTask
    state: str


@dataclass
class _LeaseCleanupRecord:
    lease: object
    attempts: int = 0
    context_id: str | None = None


@dataclass
class _AdmissionReservation:
    request: ActionRequest
    lease: object | None = None
    cleanup_pending: bool = False
    release_attempts: int = 0


@dataclass
class _IngressSession:
    """Coordinator-owned admission state; never handed to a widget."""

    key: str
    generation: int
    context_id: str
    expires_at: float
    open: bool = True
    exhausted: bool = False
    captures: int = 0
    receipts: dict = field(default_factory=dict)


@dataclass
class _IngressAdmissionSlot:
    """Filled under the coordinator lock at the admission decision."""

    submission_key: str
    result: TaskAdmission | None = None
    receipt: IngressReceipt | None = None


@dataclass(frozen=True)
class IngressReceipt:
    submission_key: str | None
    status: str
    task_key: str | None = None
    error_code: str | None = None


class DispatchWorker(QThread):
    """One QThread running the coordinator's controlled serial loop."""

    result_ready = pyqtSignal(object)

    def __init__(self, coordinator, parent=None):
        super().__init__(parent)
        self._coordinator = coordinator

    def run(self):
        self._coordinator._worker_run()


class DispatchCoordinator(QObject):
    """Own task admission, worker startup, FIFO drain and final resource close."""

    task_completed = pyqtSignal(object)
    closed_signal = pyqtSignal(object)

    def __init__(self, dispatcher: ActionDispatcher, authority: SourceAuthority,
                 logger, audit_ownership, parent=None, *, clock=time.monotonic,
                 startup_timeout=STARTUP_TIMEOUT_SECONDS, defer_start=False):
        super().__init__(parent)
        if not isinstance(dispatcher, ActionDispatcher) or not isinstance(authority, SourceAuthority):
            raise TypeError("dispatch coordinator dependencies are invalid")
        if (isinstance(startup_timeout, bool) or not isinstance(startup_timeout, (int, float))
                or startup_timeout <= 0):
            raise ValueError("startup_timeout must be positive")
        self._dispatcher = dispatcher
        self._authority = authority
        self._logger = logger
        self._audit_ownership = audit_ownership
        self._clock = clock
        self._startup_timeout = float(startup_timeout)
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._state = "NEW"
        self._startup_deadline = None
        self._ready_at = None
        self._startup_event = threading.Event()
        self._startup_abandoned = False
        self._startup_failure = None
        self._started = False
        self._queue = deque()
        self._tasks = {}
        self._lease_ledger = {}
        self._admission_reservations = {}
        self._ingress_sessions = {}
        self._ingress_owner = None
        self._ingress_opening = 0
        self._retiring_contexts = {}
        self._ingress_receipt_count = 0
        self._ingress_generation = 0
        self._active_task_id = None
        self._failures = []
        self._shutdown_unresolved = False
        self._close_result = None
        self._cleanup_started = False
        self._thread_joined = False
        self._dispatcher_shutdown_confirmed = False
        self._worker = DispatchWorker(self)
        self._worker.result_ready.connect(self._on_worker_result, Qt.ConnectionType.QueuedConnection)
        self._worker.finished.connect(self._on_worker_finished, Qt.ConnectionType.QueuedConnection)
        if not defer_start:
            self.start_worker()

    @property
    def worker(self):
        """Internal composition/test access to the QThread, not a handler route."""
        return self._worker

    @property
    def closed(self):
        with self._lock:
            return self._state == "CLOSED"

    @property
    def worker_terminated(self):
        with self._lock:
            return self._thread_joined

    def snapshot(self):
        with self._lock:
            return CoordinatorSnapshot(
                self._state, len(self._queue), int(self._active_task_id is not None),
                len(self._tasks) + len(self._admission_reservations),
                len(self._lease_ledger) + sum(1 for reservation in self._admission_reservations.values()
                                              if reservation.lease is not None),
                self._state == "ACCEPTING",
                self._state == "CLOSED", tuple(self._failures))

    def start_worker(self):
        """Start exactly once after all GUI-thread queued signal wiring exists."""
        with self._lock:
            if self._started or self._state != "NEW":
                raise RuntimeError("dispatch worker startup already decided")
            self._started = True
        self._begin_worker()

    def _begin_worker(self):
        with self._condition:
            self._state = "STARTING"
            self._startup_deadline = self._clock() + self._startup_timeout
        try:
            # QThread.start() is void in PyQt6. Its return value cannot prove startup.
            self._worker.start()
        except BaseException as exc:
            with self._condition:
                if self._state == "STARTING":
                    self._state = "FAILED_DRAINING"
                    self._startup_abandoned = True
                    self._startup_failure = "worker_start_failed"
                    self._failures.append("worker_start_failed")
                    self._condition.notify_all()
                else:
                    self._state = "FAILED_DRAINING"
                    self._startup_abandoned = True
                    self._startup_failure = "startup_state_invariant_failed"
                    self._failures.append("startup_state_invariant_failed")
                    self._condition.notify_all()
            # Retain this coordinator and every dependency. A thrown start call
            # does not establish that the native thread never began.
            return
        try:
            remaining = max(0.0, self._startup_deadline - self._clock())
            self._startup_event.wait(remaining)
            with self._condition:
                if self._state != "STARTING":
                    return
                if (self._ready_at is not None and self._ready_at < self._startup_deadline
                        and self._worker.isRunning() and not self._worker.isFinished()):
                    self._state = "ACCEPTING"
                else:
                    self._state = "FAILED_DRAINING"
                    self._startup_abandoned = True
                    self._startup_failure = "worker_readiness_timeout"
                    self._failures.append("worker_readiness_timeout")
                self._condition.notify_all()
        except BaseException:
            with self._condition:
                if self._state == "STARTING":
                    self._state = "FAILED_DRAINING"
                    self._startup_abandoned = True
                    self._startup_failure = "worker_readiness_check_failed"
                    self._failures.append("worker_readiness_check_failed")
                else:
                    self._state = "FAILED_DRAINING"
                    self._startup_abandoned = True
                    self._startup_failure = "startup_state_invariant_failed"
                    self._failures.append("startup_state_invariant_failed")
                self._condition.notify_all()

    def _worker_run(self):
        # This is deliberately the first point where run() touches coordinator
        # state. No dispatcher, logger, or task queue access is allowed before
        # the GUI thread commits ACCEPTING.
        with self._condition:
            if self._state == "STARTING" and self._clock() < self._startup_deadline:
                self._ready_at = self._clock()
                self._startup_event.set()
                while self._state == "STARTING":
                    self._condition.wait()
            if self._startup_abandoned:
                return
            if self._state not in {"ACCEPTING", "DRAINING", "FAILED_DRAINING"}:
                return

        while True:
            task = None
            cleanup = None
            retirement = None
            with self._condition:
                now = self._clock()
                for session in tuple(self._ingress_sessions.values()):
                    if session.open and now >= session.expires_at:
                        self._close_ingress_locked(session)
                while (not self._queue and not self._lease_ledger and not self._retiring_contexts
                       and self._state == "ACCEPTING"):
                    deadlines = [s.expires_at for s in self._ingress_sessions.values() if s.open]
                    self._condition.wait(max(0, min(deadlines) - self._clock()) if deadlines else None)
                    now = self._clock()
                    for session in tuple(self._ingress_sessions.values()):
                        if session.open and now >= session.expires_at:
                            self._close_ingress_locked(session)
                for context_id, session in self._retiring_contexts.items():
                    if (not session.captures
                            and not any(r.context_id in (None, context_id) for r in self._lease_ledger.values())
                            and not any(r.task.request.context_id == context_id for r in self._tasks.values())
                            and not any(r.request.context_id == context_id
                                        for r in self._admission_reservations.values())):
                        retirement = (context_id, session)
                        break
                if retirement is not None:
                    pass
                elif self._queue:
                    task = self._queue.popleft()
                    record = self._tasks[task.task_id]
                    record.state = "ACTIVE"
                    self._active_task_id = task.task_id
                elif self._lease_ledger:
                    task_id, cleanup_record = next(iter(self._lease_ledger.items()))
                    if cleanup_record.attempts >= LEASE_RELEASE_MAX_ATTEMPTS:
                        # Keep an unresolved ledger entry; never spin on a broken lease.
                        if self._state == "ACCEPTING":
                            self._state = "FAILED_DRAINING"
                        if "context_lease_release_unresolved" not in self._failures:
                            self._failures.append("context_lease_release_unresolved")
                        break
                    else:
                        cleanup_record.attempts += 1
                        cleanup = (task_id, cleanup_record)
                elif any(reservation.cleanup_pending
                         for reservation in self._admission_reservations.values()):
                    reservation_id, reservation = next(
                        (key, value) for key, value in self._admission_reservations.items()
                        if value.cleanup_pending)
                    if reservation.release_attempts >= LEASE_RELEASE_MAX_ATTEMPTS:
                        if "context_lease_release_unresolved" not in self._failures:
                            self._failures.append("context_lease_release_unresolved")
                        self._state = "FAILED_DRAINING"
                        break
                    reservation.release_attempts += 1
                    cleanup = (reservation_id, reservation)
                elif self._state in {"DRAINING", "FAILED_DRAINING"}:
                    if self._admission_reservations or self._ingress_opening or self._retiring_contexts:
                        self._condition.wait()
                        continue
                    break
                else:
                    if self._retiring_contexts:
                        self._condition.wait()
                    continue

            if retirement is not None:
                context_id, session = retirement
                try:
                    retired = self._authority.retire_context(context_id)
                except BaseException:
                    retired = False
                with self._condition:
                    if retired:
                        self._retiring_contexts.pop(context_id, None)
                        self._ingress_sessions.pop(session.key, None)
                        self._ingress_receipt_count -= len(session.receipts or ())
                    else:
                        # Retain the exact context and resources on uncertain cleanup.
                        self._shutdown_unresolved = True
                        self._state = "FAILED_DRAINING"
                        self._failures.append("ingress_context_retirement_failed")
                    self._condition.notify_all()
                if not retired:
                    break
                continue

            if cleanup is not None:
                item_id, cleanup_record = cleanup
                released = self._try_release(cleanup_record.lease)
                with self._condition:
                    is_admission_reservation = isinstance(cleanup_record, _AdmissionReservation)
                    attempts = (cleanup_record.release_attempts if is_admission_reservation
                                else cleanup_record.attempts)
                    if released:
                        if is_admission_reservation:
                            self._settle_reservation_locked(item_id)
                        else:
                            self._lease_ledger.pop(item_id, None)
                            self._tasks.pop(item_id, None)
                    elif attempts >= LEASE_RELEASE_MAX_ATTEMPTS:
                        if "context_lease_release_unresolved" not in self._failures:
                            self._failures.append("context_lease_release_unresolved")
                        self._state = "FAILED_DRAINING"
                    self._condition.notify_all()
                if not released and attempts >= LEASE_RELEASE_MAX_ATTEMPTS:
                    break
                continue

            if task is None:
                continue
            result = None
            error_code = None
            try:
                if task.operation is not DispatchOperation.SUBMIT:
                    error_code = "unsupported_dispatch_operation"
                else:
                    result = self._dispatcher.submit(task.request)
            except BaseException:
                error_code = "worker_dispatch_failed"

            with self._condition:
                cleanup_record = self._lease_ledger.get(task.task_id)
                if cleanup_record is None:
                    cleanup_record = _LeaseCleanupRecord(task.context_lease, context_id=task.request.context_id)
                    self._lease_ledger[task.task_id] = cleanup_record
                cleanup_record.attempts += 1
            release_ok = self._try_release(task.context_lease)
            with self._condition:
                self._active_task_id = None
                if release_ok:
                    self._lease_ledger.pop(task.task_id, None)
                    self._tasks.pop(task.task_id, None)
                else:
                    record = self._tasks.get(task.task_id)
                    if record is not None:
                        record.state = "LEASE_RELEASE_PENDING"
                    self._lease_ledger[task.task_id] = cleanup_record
                self._condition.notify_all()

            if not release_ok:
                # One bounded retry is allowed because ContextLease.release is
                # explicitly idempotent. This is cleanup only; the handler is
                # never re-entered.
                with self._condition:
                    cleanup_record.attempts += 1
                if self._try_release(task.context_lease):
                    with self._condition:
                        self._lease_ledger.pop(task.task_id, None)
                        self._tasks.pop(task.task_id, None)
                        self._condition.notify_all()
                else:
                    with self._condition:
                        self._state = "FAILED_DRAINING"
                        if "context_lease_release_unresolved" not in self._failures:
                            self._failures.append("context_lease_release_unresolved")
                        self._condition.notify_all()
                    error_code = "context_lease_release_unresolved"
            self._worker.result_ready.emit(TaskResult(task.task_id, result, error_code))

        try:
            if self._shutdown_unresolved:
                return
            shutdown_failures = self._dispatcher.shutdown()
            if shutdown_failures:
                with self._condition:
                    self._shutdown_unresolved = True
                    self._failures.extend("dispatcher_" + str(item) for item in shutdown_failures)
            else:
                with self._condition:
                    self._dispatcher_shutdown_confirmed = True
        except BaseException:
            with self._condition:
                self._failures.append("dispatcher_shutdown_failed")
                self._shutdown_unresolved = True
        # No dispatcher or logger access after this point.

    @staticmethod
    def _try_release(lease):
        try:
            return lease.release() is True
        except BaseException:
            return False

    def _settle_reservation_locked(self, reservation_id):
        if reservation_id not in self._admission_reservations:
            self._state = "FAILED_DRAINING"
            if "admission_reservation_invariant_failed" not in self._failures:
                self._failures.append("admission_reservation_invariant_failed")
            self._condition.notify_all()
            return False
        self._admission_reservations.pop(reservation_id)
        self._condition.notify_all()
        return True

    def _insert_task_record_locked(self, task):
        """Small seam for atomic task-accounting failure injection in tests."""
        self._tasks[task.task_id] = _TaskRecord(task, "QUEUED")
        self._lease_ledger[task.task_id] = _LeaseCleanupRecord(task.context_lease, context_id=task.request.context_id)
        self._queue.append(task)

    def _ingress_open_locked(self, session):
        if (self._ingress_sessions.get(session.key) is not session or not session.open
                or self._state != "ACCEPTING"):
            return False
        if self._clock() >= session.expires_at:
            self._close_ingress_locked(session)
            return False
        return True

    def _close_ingress_locked(self, session):
        if self._ingress_sessions.get(session.key) is session and session.open:
            session.open = False
            self._retiring_contexts[session.context_id] = session
            self._condition.notify_all()

    def admit_request(self, request: ActionRequest) -> TaskAdmission:
        return self._admit_request(request)

    def _admit_request(self, request, session=None, slot=None) -> TaskAdmission:
        def finish_locked(result):
            if slot is not None:
                slot.result = result
                status = ("admitted" if result.accepted else "dispatch_queue_full"
                          if result.error_code == "dispatch_queue_full" else "denied")
                slot.receipt = IngressReceipt(slot.submission_key, status, result.task_id, result.error_code)
            return result

        if not isinstance(request, ActionRequest):
            return TaskAdmission(False, error_code="invalid_request")
        reservation_id = "admission-" + uuid.uuid4().hex
        task_id = "task-" + uuid.uuid4().hex
        with self._condition:
            if session is not None and (not self._ingress_open_locked(session)
                                        or request.context_id != session.context_id):
                return finish_locked(TaskAdmission(False, error_code="session_closed"))
            if self._state != "ACCEPTING":
                return finish_locked(TaskAdmission(False, error_code="dispatch_not_accepting"))
            if len(self._queue) + len(self._admission_reservations) >= QUEUE_CAPACITY:
                return finish_locked(TaskAdmission(False, error_code="dispatch_queue_full"))
            self._admission_reservations[reservation_id] = _AdmissionReservation(request)
            self._condition.notify_all()
        try:
            lease = self._authority.lease_context(request.context_id)
        except BaseException as exc:
            uncertain_lease = getattr(exc, "lease", None)
            with self._condition:
                if uncertain_lease is not None:
                    reservation = self._admission_reservations.get(reservation_id)
                    if reservation is not None:
                        reservation.lease = uncertain_lease
                    task = DispatchTask(task_id, DispatchOperation.SUBMIT, request, uncertain_lease)
                    try:
                        self._lease_ledger[task_id] = _LeaseCleanupRecord(uncertain_lease, context_id=request.context_id)
                    except BaseException:
                        # Retain the exact lease on the reservation until the
                        # coordinator can prove cleanup; do not settle it.
                        reservation = self._admission_reservations.get(reservation_id)
                        if reservation is not None:
                            reservation.cleanup_pending = True
                        self._state = "FAILED_DRAINING"
                        self._failures.append("context_lease_ledger_insert_failed")
                        self._condition.notify_all()
                        return finish_locked(TaskAdmission(False, error_code="context_lease_acquire_ambiguous"))
                if self._state == "ACCEPTING":
                    self._state = "FAILED_DRAINING"
                    self._failures.append("context_lease_acquire_ambiguous")
                self._settle_reservation_locked(reservation_id)
                return finish_locked(TaskAdmission(False, error_code="context_lease_acquire_ambiguous"))
        if lease is None:
            with self._condition:
                self._settle_reservation_locked(reservation_id)
                return finish_locked(TaskAdmission(False, error_code="context_lease_unavailable"))

        task = DispatchTask(task_id, DispatchOperation.SUBMIT, request, lease)
        error_code = None
        with self._condition:
            reservation = self._admission_reservations.get(reservation_id)
            if reservation is not None:
                reservation.lease = lease
            if reservation_id not in self._admission_reservations:
                error_code = "admission_reservation_invariant_failed"
                self._state = "FAILED_DRAINING"
            elif self._state != "ACCEPTING":
                error_code = "dispatch_not_accepting"
            elif session is not None and not self._ingress_open_locked(session):
                error_code = "session_closed"
            else:
                try:
                    self._insert_task_record_locked(task)
                except BaseException:
                    self._queue = deque(item for item in self._queue if item.task_id != task_id)
                    self._tasks.pop(task_id, None)
                    self._lease_ledger.pop(task_id, None)
                    error_code = "task_admission_failed"
                    self._state = "FAILED_DRAINING"
                    if error_code not in self._failures:
                        self._failures.append(error_code)
                else:
                    self._settle_reservation_locked(reservation_id)
                    self._condition.notify()
                    return finish_locked(TaskAdmission(True, task_id))

        # Keep the reservation live while release is attempted. If cleanup
        # fails, write the exact lease into the independent retry ledger before
        # the worker is allowed to finish draining.
        if not self._try_release(lease):
            with self._condition:
                try:
                    self._lease_ledger[task_id] = _LeaseCleanupRecord(lease, attempts=1, context_id=request.context_id)
                except BaseException:
                    reservation = self._admission_reservations.get(reservation_id)
                    if reservation is not None:
                        reservation.cleanup_pending = True
                        reservation.release_attempts = 1
                    self._state = "FAILED_DRAINING"
                    if "context_lease_ledger_insert_failed" not in self._failures:
                        self._failures.append("context_lease_ledger_insert_failed")
                    self._condition.notify_all()
                    return finish_locked(TaskAdmission(False, error_code="context_lease_release_unresolved"))
                self._state = "FAILED_DRAINING"
                if "context_lease_release_unresolved" not in self._failures:
                    self._failures.append("context_lease_release_unresolved")
                self._settle_reservation_locked(reservation_id)
            error_code = "context_lease_release_unresolved"
        else:
            with self._condition:
                self._settle_reservation_locked(reservation_id)
        with self._condition:
            return finish_locked(TaskAdmission(False, error_code=error_code))

    def request_drain(self):
        with self._condition:
            if self._state == "ACCEPTING":
                self._state = "DRAINING"
                for session in tuple(self._ingress_sessions.values()):
                    self._close_ingress_locked(session)
            elif self._state == "STARTING":
                self._state = "FAILED_DRAINING"
                self._startup_abandoned = True
                self._startup_failure = "shutdown_during_startup"
            self._condition.notify_all()

    def _on_worker_result(self, result):
        if isinstance(result, TaskResult):
            self.task_completed.emit(result)

    def _on_worker_finished(self):
        # QThread.finished is queued to this GUI-affinity object. wait(0) is a
        # nonblocking native-termination confirmation, never a GUI wait.
        if not self._worker.wait(0):
            QTimer.singleShot(10, self._on_worker_finished)
            return
        with self._condition:
            self._thread_joined = True
        # wait(0) has proven native termination; deleteLater runs on the
        # QThread object's GUI affinity thread and never destroys a live thread.
        self._worker.deleteLater()
        with self._condition:
            unresolved = bool(self._tasks or self._lease_ledger or self._admission_reservations
                              or self._ingress_opening or self._retiring_contexts or self._ingress_sessions
                              or self._shutdown_unresolved)
            startup_abandoned = self._startup_abandoned
        if unresolved:
            with self._condition:
                if self._state != "CLOSED":
                    self._state = "FAILED_DRAINING"
            return
        if not self._dispatcher_shutdown_confirmed:
            # The worker's startup-abandonment branch is forbidden from
            # touching permission dependencies. Once native termination is
            # proven, this coordinator-owned fallback confirms shutdown before
            # logger closure. No admission was possible before ACCEPTING, so
            # this call has no task/prompt audit work on this path.
            if not startup_abandoned:
                with self._condition:
                    self._shutdown_unresolved = True
                    self._failures.append("dispatcher_shutdown_unconfirmed")
                    self._state = "FAILED_DRAINING"
                return
            try:
                shutdown_failures = tuple(self._dispatcher.shutdown())
            except BaseException:
                shutdown_failures = ("dispatcher_shutdown_failed",)
            with self._condition:
                if shutdown_failures:
                    self._shutdown_unresolved = True
                    self._failures.extend("dispatcher_" + str(item) for item in shutdown_failures)
                    self._state = "FAILED_DRAINING"
                    return
                self._dispatcher_shutdown_confirmed = True
        self._finalize_resources()

    def _finalize_resources(self):
        with self._condition:
            if self._cleanup_started or self._state == "CLOSED":
                return
            self._cleanup_started = True
        failures = []
        try:
            self._logger.close()
            if not self._logger.closed:
                failures.append("audit_logger_close_unconfirmed")
        except BaseException:
            failures.append("audit_logger_close_failed")
        if not failures:
            try:
                self._audit_ownership.release()
                if self._audit_ownership.release_state != "RELEASED":
                    failures.append("audit_ownership_release_unconfirmed")
            except BaseException:
                failures.append("audit_ownership_release_failed")
        with self._condition:
            reported_failures = tuple(self._failures)
        result = (not failures and not reported_failures, reported_failures + tuple(failures))
        with self._condition:
            if failures:
                self._failures.extend(failures)
                self._cleanup_started = False
                self._state = "FAILED_DRAINING"
            else:
                self._state = "CLOSED"
                self._close_result = result
            self._condition.notify_all()
        if not failures:
            self.closed_signal.emit(result)


__all__ = ["QUEUE_CAPACITY", "STARTUP_TIMEOUT_SECONDS", "DispatchOperation", "DispatchTask",
           "TaskAdmission", "TaskResult", "CoordinatorSnapshot", "DispatchWorker",
           "DispatchCoordinator"]
