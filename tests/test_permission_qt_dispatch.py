"""Deterministic tests for the Stage 5.2-I dispatch substrate."""

from collections import deque
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from noxapp.permissions.confirmation import ConfirmationManager
from noxapp.permissions.dispatcher import ActionDispatcher, ActionHandlerRegistry
from noxapp.permissions.logging import ActionLogger
from noxapp.permissions.models import ActionRequest, SourceAuthority
from noxapp.permissions.policy import PermissionPolicy
from noxapp.permissions.qt_dispatch import (DispatchCoordinator, DispatchOperation,
                                             DispatchWorker, QUEUE_CAPACITY)
from noxapp.permissions.registry import build_default_registry
from noxapp.permissions.runtime import AuditPathOwnership


class QtDispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self._stacks = []

    def stack(self, handler=None, *, clock=time.monotonic, startup_timeout=1.0):
        root = Path(self.temp.name)
        path = root / ("audit-%d.jsonl" % len(self._stacks))
        owner = AuditPathOwnership(path).acquire()
        logger = ActionLogger(path)
        authority = SourceAuthority({"voice"}, clock=clock)
        registry = build_default_registry()
        policy = PermissionPolicy(registry, authority)
        confirmations = ConfirmationManager(policy)
        handlers = ActionHandlerRegistry()
        if handler is not None:
            handlers.register("system.dark_mode", handler)
        handlers.freeze()
        dispatcher = ActionDispatcher(registry, policy, confirmations, logger, handlers, authority)
        coordinator = DispatchCoordinator(dispatcher, authority, logger, owner,
                                          clock=clock, startup_timeout=startup_timeout)
        value = {"owner": owner, "logger": logger, "authority": authority,
                 "dispatcher": dispatcher, "coordinator": coordinator}
        self._stacks.append(value)
        self.addCleanup(self._cleanup_stack, value)
        return value

    def request(self, stack, value="x"):
        source = stack["authority"].issue("voice")
        context = stack["authority"].issue_context()
        return ActionRequest("system.dark_mode", {"dark": value == "on"}, source, context)

    def pump_until(self, predicate, timeout=3.0):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            threading.Event().wait(0.001)
        self.app.processEvents()
        return predicate()

    def _cleanup_stack(self, stack):
        coordinator = stack["coordinator"]
        coordinator.request_drain()
        self.pump_until(lambda: coordinator.closed, timeout=5.0)
        # If a test deliberately leaves an unresolved injected lease, remove
        # only its test-owned OS resources after proving the worker is no longer
        # running. Never close audit resources underneath a live fake handler.
        if coordinator.worker_terminated or not coordinator.worker.isRunning():
            if not stack["logger"].closed:
                stack["logger"].close()
            if stack["owner"].owned:
                stack["owner"].release()

    def test_fifo_single_active_worker_and_queued_results(self):
        entered = threading.Event()
        release = threading.Event()
        order = []
        handler_threads = []
        active = 0
        maximum_active = 0
        lock = threading.Lock()

        def handler(request, _context):
            nonlocal active, maximum_active
            value = request.params["dark"]
            with lock:
                handler_threads.append(threading.get_ident())
                active += 1
                maximum_active = max(maximum_active, active)
                order.append(value)
                first = len(order) == 1
            if first:
                entered.set()
                release.wait()
            with lock:
                active -= 1
            return value

        stack = self.stack(handler)
        self.addCleanup(release.set)
        coordinator = stack["coordinator"]
        results = []
        completed = threading.Event()
        coordinator.task_completed.connect(lambda item: (results.append(item), completed.set()
                                                           if len(results) == 3 else None))
        admissions = [coordinator.admit_request(self.request(stack, value))
                      for value in ("on", "off", "on")]
        self.assertTrue(all(item.accepted for item in admissions))
        self.assertTrue(entered.wait(1))
        release.set()
        self.assertTrue(self.pump_until(lambda: len(results) == 3))
        self.assertEqual(order, [True, False, True])
        self.assertEqual(maximum_active, 1)
        self.assertTrue(all(thread_id != threading.get_ident() for thread_id in handler_threads))
        self.assertTrue(all(item.result.status == "completed" for item in results))

    def test_capacity_boundary_and_concurrent_admission(self):
        entered = threading.Event()
        release = threading.Event()

        def handler(_request, _context):
            entered.set()
            release.wait()

        stack = self.stack(handler)
        coordinator = stack["coordinator"]
        barrier = threading.Barrier(QUEUE_CAPACITY + 9)
        results = []
        result_lock = threading.Lock()
        all_done = threading.Event()
        completion_count = [0]

        def completed(_item):
            completion_count[0] += 1
            if completion_count[0] == QUEUE_CAPACITY + 1:
                all_done.set()

        stack["coordinator"].task_completed.connect(completed)

        def submitter():
            request = self.request(stack)
            barrier.wait(timeout=5)
            result = coordinator.admit_request(request)
            with result_lock:
                results.append(result)

        workers = [threading.Thread(target=submitter) for _ in range(QUEUE_CAPACITY + 8)]
        try:
            self.addCleanup(release.set)
            self.assertTrue(coordinator.admit_request(self.request(stack)).accepted)
            self.assertTrue(entered.wait(1))
            for worker in workers:
                worker.start()
            barrier.wait(timeout=5)
            for worker in workers:
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())
            self.assertEqual(sum(item.accepted for item in results), QUEUE_CAPACITY)
            self.assertEqual(sum(item.error_code == "dispatch_queue_full" for item in results), 8)
            self.assertEqual(coordinator.snapshot().queued, QUEUE_CAPACITY)
        finally:
            # The handler has no timeout: the test owns the release boundary.
            release.set()
        self.assertTrue(self.pump_until(all_done.is_set, timeout=5))
        self.assertEqual(coordinator.snapshot().accounted, 0)
        coordinator.request_drain()

    def test_shutdown_waits_for_inflight_admission_and_unresolved_candidate_lease(self):
        stack = self.stack()
        coordinator = stack["coordinator"]
        acquiring = threading.Event()
        finish_acquire = threading.Event()
        retry_entered = threading.Event()
        finish_retry = threading.Event()
        calls = []

        class Lease:
            def release(self):
                calls.append(threading.get_ident())
                if len(calls) == 1:
                    return False
                retry_entered.set()
                return finish_retry.wait(5)

        def paused_lease(_context_id):
            acquiring.set()
            if not finish_acquire.wait(5):
                raise AssertionError("test did not release lease acquisition")
            return Lease()

        admission_result = []
        settled = []
        original_settle = coordinator._settle_reservation_locked

        def tracked_settle(reservation_id):
            settled.append(reservation_id)
            return original_settle(reservation_id)

        coordinator._settle_reservation_locked = tracked_settle
        with mock.patch.object(stack["authority"], "lease_context", side_effect=paused_lease):
            submitter = threading.Thread(
                target=lambda: admission_result.append(coordinator.admit_request(self.request(stack))))
            submitter.start()
            self.assertTrue(acquiring.wait(2))
            self.assertEqual(coordinator.snapshot().accounted, 1)
            coordinator.request_drain()
            self.app.processEvents()
            self.assertFalse(coordinator.closed)
            self.assertFalse(stack["logger"].closed)
            self.assertTrue(stack["owner"].owned)
            finish_acquire.set()
            self.assertTrue(retry_entered.wait(2))
            self.assertFalse(coordinator.closed)
            self.assertFalse(stack["logger"].closed)
            self.assertTrue(stack["owner"].owned)
            finish_retry.set()
            submitter.join(timeout=3)
            self.assertFalse(submitter.is_alive())
        self.assertEqual(len(admission_result), 1)
        self.assertFalse(admission_result[0].accepted)
        self.assertEqual(admission_result[0].error_code, "context_lease_release_unresolved")
        self.assertEqual(len(settled), 1)
        self.assertEqual(len(set(settled)), 1)
        self.assertEqual(len(coordinator._admission_reservations), 0)
        self.assertTrue(self.pump_until(lambda: coordinator.closed, timeout=5))
        self.assertEqual(coordinator.snapshot().accounted, 0)
        self.assertEqual(len(calls), 2)

    def test_concurrent_admission_and_shutdown_settle_reservation_once(self):
        stack = self.stack()
        coordinator = stack["coordinator"]
        barrier = threading.Barrier(3)
        admission_results = []
        settled = []
        original_settle = coordinator._settle_reservation_locked

        def tracked_settle(reservation_id):
            settled.append(reservation_id)
            return original_settle(reservation_id)

        coordinator._settle_reservation_locked = tracked_settle

        def submit():
            barrier.wait(timeout=3)
            admission_results.append(coordinator.admit_request(self.request(stack)))

        def drain():
            barrier.wait(timeout=3)
            coordinator.request_drain()

        threads = [threading.Thread(target=submit), threading.Thread(target=drain)]
        for thread in threads:
            thread.start()
        barrier.wait(timeout=3)
        for thread in threads:
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
        self.assertEqual(len(admission_results), 1)
        if admission_results[0].accepted:
            self.assertEqual(len(settled), 1)
        else:
            self.assertEqual(admission_results[0].error_code, "dispatch_not_accepting")
            self.assertLessEqual(len(settled), 1)
        self.assertTrue(self.pump_until(lambda: coordinator.closed, timeout=5))
        self.assertEqual(coordinator.snapshot().accounted, 0)
        self.assertEqual(coordinator.snapshot().unresolved_leases, 0)
        self.assertEqual(len(coordinator._admission_reservations), 0)

    def test_shutdown_wins_before_admission_reservation_without_lease_work(self):
        stack = self.stack()
        coordinator = stack["coordinator"]
        with mock.patch.object(stack["authority"], "lease_context") as lease_context:
            coordinator.request_drain()
            result = coordinator.admit_request(self.request(stack))
        self.assertFalse(result.accepted)
        self.assertEqual(result.error_code, "dispatch_not_accepting")
        lease_context.assert_not_called()
        self.assertEqual(len(coordinator._admission_reservations), 0)
        self.assertTrue(self.pump_until(lambda: coordinator.closed, timeout=3))

    def test_task_accounting_failure_and_lease_release_failure_are_bounded(self):
        handler_calls = []
        stack = self.stack(lambda *_args: handler_calls.append("ran"))
        coordinator = stack["coordinator"]
        release_calls = []

        class BrokenLease:
            def release(self):
                release_calls.append(1)
                return False

        with mock.patch.object(stack["authority"], "lease_context", return_value=BrokenLease()), \
             mock.patch.object(coordinator, "_insert_task_record_locked",
                               side_effect=MemoryError("injected accounting insertion failure")):
            admission = coordinator.admit_request(self.request(stack))
        self.assertFalse(admission.accepted)
        self.assertEqual(admission.error_code, "context_lease_release_unresolved")
        self.assertTrue(self.pump_until(lambda: coordinator.worker_terminated, timeout=3))
        snap = coordinator.snapshot()
        self.assertEqual(snap.state, "FAILED_DRAINING")
        self.assertEqual(snap.unresolved_leases, 1)
        self.assertEqual(snap.accounted, 0)
        self.assertEqual(len(release_calls), 2)
        self.assertEqual(handler_calls, [])
        self.assertFalse(stack["logger"].closed)
        self.assertTrue(stack["owner"].owned)

    def test_lease_ledger_insertion_failure_keeps_reservation_until_retry_succeeds(self):
        handler_calls = []
        stack = self.stack(lambda *_args: handler_calls.append("ran"))
        coordinator = stack["coordinator"]
        release_calls = []

        class FlakyLease:
            def release(self):
                release_calls.append(1)
                return len(release_calls) >= 2

        class FailingLedger(dict):
            def __setitem__(self, _key, _value):
                raise MemoryError("injected cleanup ledger insertion failure")

        coordinator._lease_ledger = FailingLedger()
        with mock.patch.object(stack["authority"], "lease_context", return_value=FlakyLease()):
            admission = coordinator.admit_request(self.request(stack))
        self.assertFalse(admission.accepted)
        self.assertEqual(admission.error_code, "context_lease_release_unresolved")
        self.assertTrue(self.pump_until(lambda: coordinator.closed, timeout=3))
        self.assertEqual(len(release_calls), 2)
        self.assertEqual(coordinator.snapshot().accounted, 0)
        self.assertEqual(coordinator.snapshot().unresolved_leases, 0)
        self.assertEqual(handler_calls, [])

    def test_startup_abandonment_confirms_dispatcher_shutdown_before_logger_close(self):
        parts = self._build_parts()
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        shutdown_calls = []
        original_shutdown = parts["dispatcher"].shutdown

        def tracked_shutdown():
            shutdown_calls.append(threading.get_ident())
            return original_shutdown()

        parts["dispatcher"].shutdown = tracked_shutdown
        original_start = DispatchWorker.start

        def start_after_timeout(worker):
            clock.now = 1.0
            original_start(worker)

        with mock.patch.object(DispatchWorker, "start", start_after_timeout):
            coordinator = DispatchCoordinator(parts["dispatcher"], parts["authority"],
                                              parts["logger"], parts["owner"], clock=clock,
                                              startup_timeout=0.05)
        self.assertEqual(coordinator.snapshot().state, "FAILED_DRAINING")
        self.assertTrue(self.pump_until(lambda: coordinator.closed, timeout=3))
        self.assertEqual(len(shutdown_calls), 1)
        self.assertTrue(coordinator._dispatcher_shutdown_confirmed)
        self.assertTrue(parts["logger"].closed)
        self.assertFalse(parts["owner"].owned)

    def test_startup_abandonment_keeps_resources_if_dispatcher_shutdown_is_unconfirmed(self):
        parts = self._build_parts()
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        calls = []
        parts["dispatcher"].shutdown = lambda: (calls.append(1), ("injected_failure",))[1]
        original_start = DispatchWorker.start

        def start_after_timeout(worker):
            clock.now = 1.0
            original_start(worker)

        with mock.patch.object(DispatchWorker, "start", start_after_timeout):
            coordinator = DispatchCoordinator(parts["dispatcher"], parts["authority"],
                                              parts["logger"], parts["owner"], clock=clock,
                                              startup_timeout=0.05)
        self.assertTrue(self.pump_until(lambda: coordinator.worker_terminated, timeout=3))
        self.app.processEvents()
        self.assertEqual(calls, [1])
        self.assertFalse(coordinator.closed)
        self.assertFalse(parts["logger"].closed)
        self.assertTrue(parts["owner"].owned)
        self.assertIn("dispatcher_injected_failure", coordinator.snapshot().failure_codes)

    def test_callable_is_not_an_admissible_task_and_empty_registry_is_not_exposed(self):
        stack = self.stack(lambda _request, _context: "fake")
        admission = stack["coordinator"].admit_request(lambda: "not a task")
        self.assertFalse(admission.accepted)
        self.assertEqual(admission.error_code, "invalid_request")
        self.assertEqual(stack["coordinator"].snapshot().accounted, 0)
        self.assertTrue(stack["dispatcher"]._handlers.frozen)

    def test_handler_exception_is_controlled_and_next_task_runs_once(self):
        calls = []

        def handler(request, _context):
            calls.append(request.params["dark"])
            if len(calls) == 1:
                raise RuntimeError("private fake error")
            return "ok"

        stack = self.stack(handler)
        results = []
        stack["coordinator"].task_completed.connect(results.append)
        self.assertTrue(stack["coordinator"].admit_request(self.request(stack)).accepted)
        self.assertTrue(stack["coordinator"].admit_request(self.request(stack)).accepted)
        self.assertTrue(self.pump_until(lambda: len(results) == 2))
        self.assertEqual([item.result.status for item in results], ["failed", "completed"])
        self.assertEqual(calls, [False, False])
        self.assertTrue(stack["logger"].healthy)

    def test_unavailable_lease_rejects_without_task(self):
        stack = self.stack(lambda _request, _context: "fake")
        with mock.patch.object(stack["authority"], "lease_context", return_value=None):
            result = stack["coordinator"].admit_request(self.request(stack))
        self.assertFalse(result.accepted)
        self.assertEqual(result.error_code, "context_lease_unavailable")
        self.assertEqual(stack["coordinator"].snapshot().accounted, 0)

    def test_ambiguous_lease_acquisition_retains_and_releases_exact_lease(self):
        stack = self.stack(lambda _request, _context: self.fail("handler must not run"))
        lease = mock.Mock()
        cleanup_entered = threading.Event()
        finish_cleanup = threading.Event()

        def release_lease():
            cleanup_entered.set()
            return finish_cleanup.wait(5)

        lease.release.side_effect = release_lease

        class Ambiguous(RuntimeError):
            pass

        failure = Ambiguous()
        failure.lease = lease
        with mock.patch.object(stack["authority"], "lease_context", side_effect=failure):
            result = stack["coordinator"].admit_request(self.request(stack))
        self.assertFalse(result.accepted)
        self.assertEqual(result.error_code, "context_lease_acquire_ambiguous")
        self.assertEqual(stack["coordinator"].snapshot().accounted, 0)
        self.assertTrue(cleanup_entered.wait(2))
        self.assertEqual(stack["coordinator"].snapshot().unresolved_leases, 1)
        finish_cleanup.set()
        self.pump_until(lambda: stack["coordinator"].closed)
        self.assertTrue(stack["coordinator"].closed,
                        (stack["coordinator"].snapshot(), lease.release.call_count))
        lease.release.assert_called_once()
        self.assertFalse(stack["owner"].owned)

    def test_transfer_failure_rolls_back_queue_task_and_lease(self):
        stack = self.stack(lambda _request, _context: self.fail("handler must not run"))

        class FailingDeque(deque):
            def append(self, _item):
                raise RuntimeError("injected append failure")

        coordinator = stack["coordinator"]
        coordinator._queue = FailingDeque()
        result = coordinator.admit_request(self.request(stack))
        self.assertFalse(result.accepted)
        self.assertEqual(result.error_code, "task_admission_failed")
        self.assertEqual(coordinator.snapshot().queued, 0)
        self.assertEqual(coordinator.snapshot().accounted, 0)
        self.assertTrue(self.pump_until(lambda: coordinator.closed))

    def test_transfer_failure_before_task_record_creation_is_rejected(self):
        stack = self.stack(lambda _request, _context: self.fail("handler must not run"))
        coordinator = stack["coordinator"]

        class FailingMap(dict):
            def __setitem__(self, _key, _value):
                raise MemoryError("injected task-accounting failure")

        coordinator._tasks = FailingMap()
        result = coordinator.admit_request(self.request(stack))
        self.assertFalse(result.accepted)
        self.assertEqual(result.error_code, "task_admission_failed")
        self.assertEqual(coordinator.snapshot().queued, 0)
        self.assertEqual(coordinator.snapshot().accounted, 0)
        self.assertTrue(self.pump_until(lambda: coordinator.closed))

    def test_rejected_candidate_release_failure_is_reported_and_retried(self):
        stack = self.stack()
        coordinator = stack["coordinator"]
        acquiring = threading.Event()
        finish_acquire = threading.Event()
        lease = mock.Mock()
        lease.release.side_effect = [OSError("first release uncertain"), True]

        def paused_lease(_context_id):
            acquiring.set()
            if not finish_acquire.wait(5):
                raise AssertionError("test did not release lease acquisition")
            return lease

        results = []
        with mock.patch.object(stack["authority"], "lease_context", side_effect=paused_lease):
            submitter = threading.Thread(
                target=lambda: results.append(coordinator.admit_request(self.request(stack))))
            submitter.start()
            self.assertTrue(acquiring.wait(2))
            coordinator.request_drain()
            finish_acquire.set()
            submitter.join(timeout=3)
            self.assertFalse(submitter.is_alive())
        result = results[0]
        self.assertFalse(result.accepted)
        self.assertEqual(result.error_code, "context_lease_release_unresolved")
        self.assertTrue(self.pump_until(lambda: coordinator.closed, timeout=5))
        self.assertTrue(stack["coordinator"].closed, stack["coordinator"].snapshot())
        self.assertEqual(lease.release.call_count, 2)
        self.assertEqual(stack["coordinator"].snapshot().accounted, 0)

    def test_task_lease_release_failure_retries_without_reexecuting_handler(self):
        calls = []
        stack = self.stack(lambda _request, _context: calls.append("run") or "ok")
        authority = stack["authority"]
        real_lease_context = authority.lease_context
        flaky_lease = mock.Mock()
        flaky_lease.release.side_effect = [OSError("first release uncertain"), True]
        lease_calls = 0

        def leases(context_id):
            nonlocal lease_calls
            lease_calls += 1
            return flaky_lease if lease_calls == 1 else real_lease_context(context_id)

        with mock.patch.object(authority, "lease_context", side_effect=leases):
            result = stack["coordinator"].admit_request(self.request(stack))
            self.assertTrue(result.accepted)
            self.assertTrue(self.pump_until(lambda: stack["coordinator"].snapshot().accounted == 0))
        self.assertEqual(calls, ["run"])
        self.assertEqual(flaky_lease.release.call_count, 2)

    def test_shutdown_drains_admitted_work_and_rejects_new_work(self):
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def handler(request, _context):
            calls.append(request.params["dark"])
            if len(calls) == 1:
                entered.set()
                release.wait()

        stack = self.stack(handler)
        self.addCleanup(release.set)
        coordinator = stack["coordinator"]
        self.assertTrue(coordinator.admit_request(self.request(stack, "on")).accepted)
        self.assertTrue(entered.wait(1))
        self.assertTrue(coordinator.admit_request(self.request(stack, "off")).accepted)
        coordinator.request_drain()
        self.assertFalse(coordinator.admit_request(self.request(stack)).accepted)
        release.set()
        self.assertTrue(self.pump_until(lambda: coordinator.closed))
        self.assertEqual(calls, [True, False])

    def test_logger_and_audit_owner_stay_open_while_handler_is_active(self):
        entered = threading.Event()
        release = threading.Event()
        stack = self.stack(lambda _request, _context: (entered.set(), release.wait(), "done")[2])
        self.addCleanup(release.set)
        coordinator = stack["coordinator"]
        real_finalize = coordinator._finalize_resources
        joined_at_finalize = []

        def verify_join_before_close():
            joined_at_finalize.append(coordinator.worker_terminated)
            real_finalize()

        coordinator._finalize_resources = verify_join_before_close
        self.assertTrue(coordinator.admit_request(self.request(stack)).accepted)
        self.assertTrue(entered.wait(1))
        coordinator.request_drain()
        self.app.processEvents()
        self.assertFalse(stack["logger"].closed)
        self.assertTrue(stack["owner"].owned)
        self.assertFalse(coordinator.closed)
        release.set()
        self.assertTrue(self.pump_until(lambda: coordinator.closed))
        self.assertTrue(stack["logger"].closed)
        self.assertFalse(stack["owner"].owned)
        self.assertEqual(joined_at_finalize, [True])

    def test_startup_exception_overrides_recorded_readiness(self):
        stack_parts = self._build_parts()
        original_start = DispatchWorker.start
        submit_calls = []
        original_submit = stack_parts["dispatcher"].submit

        def track_submit(request):
            submit_calls.append(request)
            return original_submit(request)
        stack_parts["dispatcher"].submit = track_submit

        def ready_then_raise(worker):
            original_start(worker)
            self.assertTrue(worker._coordinator._startup_event.wait(1))
            raise RuntimeError("start wrapper failure")

        with mock.patch.object(DispatchWorker, "start", ready_then_raise):
            coordinator = DispatchCoordinator(stack_parts["dispatcher"], stack_parts["authority"],
                                              stack_parts["logger"], stack_parts["owner"])
        self.assertEqual(coordinator.snapshot().state, "FAILED_DRAINING")
        self.assertFalse(coordinator.snapshot().accepting)
        self.assertTrue(self.pump_until(lambda: coordinator.closed), coordinator.snapshot())
        self.assertIn("worker_start_failed", coordinator.snapshot().failure_codes)
        self.assertEqual(submit_calls, [])
        self.assertTrue(stack_parts["logger"].closed)
        self.assertFalse(stack_parts["owner"].owned)

    def test_start_exception_without_proven_thread_termination_retains_resources(self):
        parts = self._build_parts()
        with mock.patch.object(DispatchWorker, "start", side_effect=RuntimeError("injected start error")):
            coordinator = DispatchCoordinator(parts["dispatcher"], parts["authority"],
                                              parts["logger"], parts["owner"])
        self.assertEqual(coordinator.snapshot().state, "FAILED_DRAINING")
        self.assertFalse(coordinator.snapshot().accepting)
        self.assertFalse(coordinator.worker.isRunning())
        self.assertFalse(coordinator.worker.isFinished())
        coordinator.request_drain()
        self.app.processEvents()
        self.assertFalse(coordinator.closed)
        self.assertFalse(parts["logger"].closed)
        self.assertTrue(parts["owner"].owned)

    def _build_parts(self):
        path = Path(self.temp.name) / ("startup-%d.jsonl" % len(self._stacks))
        owner = AuditPathOwnership(path).acquire()
        logger = ActionLogger(path)
        authority = SourceAuthority({"voice"})
        registry = build_default_registry()
        policy = PermissionPolicy(registry, authority)
        confirmations = ConfirmationManager(policy)
        handlers = ActionHandlerRegistry()
        handlers.freeze()
        dispatcher = ActionDispatcher(registry, policy, confirmations, logger, handlers, authority)
        parts = {"owner": owner, "logger": logger, "authority": authority, "dispatcher": dispatcher}
        self.addCleanup(lambda: (logger.close() if not logger.closed else None,
                                 owner.release() if owner.owned else None))
        return parts

    def test_startup_deadline_is_original_deadline_not_fresh_wait(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        parts = self._build_parts()
        original_start = DispatchWorker.start

        def start_after_deadline(worker):
            clock.now = 5.0
            original_start(worker)

        with mock.patch.object(DispatchWorker, "start", start_after_deadline):
            coordinator = DispatchCoordinator(parts["dispatcher"], parts["authority"],
                                              parts["logger"], parts["owner"], clock=clock)
        self.assertEqual(coordinator.snapshot().state, "FAILED_DRAINING")
        self.assertFalse(coordinator.snapshot().accepting)
        self.assertTrue(self.pump_until(lambda: coordinator.closed, timeout=3))
        self.assertTrue(coordinator.worker_terminated)

    def test_worker_ready_before_original_deadline_can_accept(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        parts = self._build_parts()
        original_start = DispatchWorker.start

        def start_before_deadline(worker):
            clock.now = 4.999
            original_start(worker)

        with mock.patch.object(DispatchWorker, "start", start_before_deadline):
            coordinator = DispatchCoordinator(parts["dispatcher"], parts["authority"],
                                              parts["logger"], parts["owner"], clock=clock)
        self.assertEqual(coordinator.snapshot().state, "ACCEPTING")
        coordinator.request_drain()
        self.assertTrue(self.pump_until(lambda: coordinator.closed))

    def test_predeadline_readiness_wins_when_timeout_adjudication_runs_at_deadline(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        parts = self._build_parts()
        original_start = DispatchWorker.start

        def start_readiness_race(worker):
            original_start(worker)
            self.assertTrue(worker._coordinator._startup_event.wait(1))
            clock.now = 5.0  # The GUI's remaining-time wait is now exactly zero.

        with mock.patch.object(DispatchWorker, "start", start_readiness_race):
            coordinator = DispatchCoordinator(parts["dispatcher"], parts["authority"],
                                              parts["logger"], parts["owner"], clock=clock)
        self.assertEqual(coordinator.snapshot().state, "ACCEPTING")
        self.assertLess(coordinator._ready_at, coordinator._startup_deadline)
        coordinator.request_drain()
        self.assertTrue(self.pump_until(lambda: coordinator.closed))

    def test_context_lease_release_is_idempotent(self):
        stack = self.stack(lambda _request, _context: "fake")
        lease = stack["authority"].lease_context(stack["authority"].issue_context())
        self.assertTrue(lease.release())
        self.assertTrue(lease.release())
        self.assertFalse(lease.active)


if __name__ == "__main__":
    unittest.main()
