import tempfile
import threading
import time
import unittest
import gc
import weakref
from datetime import datetime
from pathlib import Path
from unittest import mock

from noxapp.permissions import (ActionDefinition, ActionDispatcher, ActionHandlerRegistry, ActionLogger, ActionPlan,
                                ActionRequest, AuditWriteResult, ConfirmationManager, PermissionPolicy,
                                ActionRegistry, ConfirmationResult, PermissionLevel, SourceAuthority,
                                build_default_registry)


class _ObservedRLock:
    """RLock wrapper exposing the worker's actual attempt/acquisition boundary."""

    def __init__(self, worker_name):
        self._inner = threading.RLock()
        self.worker_name = worker_name
        self.attempted = threading.Event()
        self.contended = threading.Event()
        self.acquired = threading.Event()

    def acquire(self, *args, **kwargs):
        if threading.current_thread().name == self.worker_name:
            self.attempted.set()
            if not self._inner.acquire(blocking=False):
                self.contended.set()
                acquired = self._inner.acquire(timeout=2)
            else:
                acquired = True
            if acquired:
                self.acquired.set()
            return acquired
        acquired = self._inner.acquire(*args, **kwargs)
        return acquired

    def release(self):
        return self._inner.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        self.release()


class ActionDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.authority = SourceAuthority({"voice", "plugin", "internal"})
        self.voice = self.authority.issue("voice")
        self.contexts = {}
        self.registry = build_default_registry()
        self.policy = PermissionPolicy(self.registry, self.authority, version=1)
        self.confirmations = ConfirmationManager(self.policy, ttl_seconds=30)
        self.logger = ActionLogger(Path(self.temp.name) / "audit.jsonl")
        self.handlers = ActionHandlerRegistry()
        self.calls = []
        for action_id in ("system.dark_mode", "file.delete_to_recycle_bin", "file.move",
                          "system.empty_recycle_bin"):
            self.handlers.register(action_id, self.handler(action_id))
        self.handlers.freeze()
        self.dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations,
                                           self.logger, self.handlers, self.authority)

    def handler(self, label):
        def run(request, context):
            self.calls.append((label, request.fingerprint, context.request_id))
            return label + "-done"
        return run

    def req(self, action="system.dark_mode", params=None, context="ctx"):
        defaults = {"system.dark_mode": {"dark": True},
                    "file.delete_to_recycle_bin": {"path": "report.pdf"},
                    "file.move": {"source": "a", "destination": "b"},
                    "system.empty_recycle_bin": {}} 
        context_id = self.contexts.setdefault(context, self.authority.issue_context())
        return ActionRequest(action, defaults[action] if params is None else params, self.voice, context_id)

    def test_green_single_use_authorization_runs_through_final_gate(self):
        result = self.dispatcher.submit(self.req())
        self.assertEqual(result.status, "completed")
        self.assertEqual(len(self.calls), 1)
        events = self.logger.read_events()
        self.assertEqual([e.event_type for e in events],
                         ["requested", "execution_ready", "execution_started", "execution_completed"])
        self.assertEqual(len({e.request_id for e in events}), 1)

    def test_yellow_confirmation_acceptance_runs_once_and_replay_is_denied(self):
        request = self.req("file.delete_to_recycle_bin")
        prompt = self.dispatcher.submit(request)
        self.assertEqual(prompt.status, "confirmation_required")
        self.assertFalse(self.calls)
        accepted = self.dispatcher.accept(prompt.prompt.handle, request)
        self.assertEqual(accepted.status, "completed")
        replay = self.dispatcher.accept(prompt.prompt.handle, request)
        self.assertNotEqual(replay.status, "completed")
        self.assertEqual(len(self.calls), 1)

    def test_rejection_and_red_action_never_invoke_handler(self):
        prompt = self.dispatcher.submit(self.req("file.delete_to_recycle_bin"))
        rejected = self.dispatcher.reject(prompt.prompt.handle)
        self.assertEqual(rejected.status, "cancelled")
        red = self.dispatcher.submit(self.req("system.empty_recycle_bin"))
        self.assertEqual(red.status, "denied")
        self.assertFalse(self.calls)

    def test_unknown_action_and_missing_handler_fail_closed(self):
        unknown = ActionRequest("unknown.action", {}, self.voice, self.authority.issue_context())
        self.assertEqual(self.dispatcher.submit(unknown).status, "denied")
        registry = ActionHandlerRegistry()
        registry.freeze()
        other = ActionDispatcher(self.registry, self.policy, self.confirmations, self.logger, registry, self.authority)
        missing = other.submit(self.req())
        self.assertEqual(missing.status, "handler_unavailable")
        self.assertFalse(self.calls)

    def test_duplicate_registration_and_registration_after_freeze_fail(self):
        registry = ActionHandlerRegistry()
        registry.register("system.dark_mode", lambda _r, _c: None)
        with self.assertRaises(ValueError):
            registry.register("system.dark_mode", lambda _r, _c: None)
        registry.freeze()
        with self.assertRaises(RuntimeError):
            registry.register("file.move", lambda _r, _c: None)

    def test_dispatcher_requires_frozen_registry_and_rejects_forged_source(self):
        with self.assertRaises(ValueError):
            ActionDispatcher(self.registry, self.policy, self.confirmations, self.logger,
                             ActionHandlerRegistry(), self.authority)
        foreign = SourceAuthority({"voice"}).issue("voice")
        forged = ActionRequest("system.dark_mode", {"dark": True}, foreign, self.authority.issue_context())
        self.assertEqual(self.dispatcher.submit(forged).error_code, "untrusted_source")
        self.assertFalse(self.logger.read_events())

    def test_requested_audit_failure_blocks_green_execution(self):
        with mock.patch.object(self.logger, "record_requested",
                               return_value=AuditWriteResult(False, "write_failed")):
            result = self.dispatcher.submit(self.req())
        self.assertEqual(result.status, "audit_failed")
        self.assertFalse(self.calls)

    def test_confirmation_audit_failure_revokes_authorization(self):
        request = self.req("file.delete_to_recycle_bin")
        prompt = self.dispatcher.submit(request)
        original = self.logger.record_confirmation
        with mock.patch.object(self.logger, "record_confirmation",
                               side_effect=lambda *args: AuditWriteResult(False, "write_failed")
                               if args[2] == "accepted" else original(*args)):
            result = self.dispatcher.accept(prompt.prompt.handle, request)
        self.assertEqual(result.status, "audit_failed")
        self.assertFalse(self.calls)

    def test_cancellation_after_yellow_acceptance_is_terminally_audited(self):
        request = self.req("file.delete_to_recycle_bin")
        prompt = self.dispatcher.submit(request)
        real_record = self.logger.record_confirmation

        def accept_then_cancel(request_id, audited_request, outcome):
            result = real_record(request_id, audited_request, outcome)
            if outcome == "accepted":
                self.dispatcher.cancel_context(audited_request.context_id)
            return result

        with mock.patch.object(self.logger, "record_confirmation", side_effect=accept_then_cancel):
            result = self.dispatcher.accept(prompt.prompt.handle, request)
        self.assertEqual(result.status, "cancelled")
        self.assertFalse(self.calls)
        events = [event.event_type for event in self.logger.read_events()]
        self.assertEqual(events, ["confirmation_requested", "confirmation_accepted", "confirmation_cancelled"])

    def test_cancellation_audit_failure_still_never_executes(self):
        request = self.req("file.delete_to_recycle_bin")
        prompt = self.dispatcher.submit(request)
        real_record = self.logger.record_confirmation

        def accept_then_cancel(request_id, audited_request, outcome):
            if outcome == "accepted":
                result = real_record(request_id, audited_request, outcome)
                self.dispatcher.cancel_context(audited_request.context_id)
                return result
            if outcome == "cancelled":
                return AuditWriteResult(False, "write_failed", request_id)
            return real_record(request_id, audited_request, outcome)

        with mock.patch.object(self.logger, "record_confirmation", side_effect=accept_then_cancel):
            result = self.dispatcher.accept(prompt.prompt.handle, request)
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(result.audit_failures, ("write_failed",))
        self.assertFalse(self.calls)

    def test_plan_acceptance_audit_failure_cancels_every_child_before_execution(self):
        plan = ActionPlan.create((self.req(), self.req("file.delete_to_recycle_bin")))
        prompt = self.dispatcher.submit_plan(plan)
        original = self.logger.record_confirmation

        def fail_one(request_id, request, outcome):
            if outcome == "accepted" and request.action_id == "file.delete_to_recycle_bin":
                return AuditWriteResult(False, "write_failed", request_id)
            return original(request_id, request, outcome)

        with mock.patch.object(self.logger, "record_confirmation", side_effect=fail_one):
            result = self.dispatcher.accept_plan(prompt.prompt.handle, plan)
        self.assertEqual(result.status, "audit_failed")
        self.assertFalse(self.calls)

    def test_expiration_is_audited_and_never_runs_handler(self):
        class Clock:
            now = 10.0
            def __call__(self):
                return self.now

        clock = Clock()
        manager = ConfirmationManager(self.policy, ttl_seconds=5, clock=clock)
        handlers = ActionHandlerRegistry()
        for action_id in ("system.dark_mode", "file.delete_to_recycle_bin"):
            handlers.register(action_id, self.handler(action_id))
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, manager, self.logger,
                                      handlers, self.authority)
        prompt = dispatcher.submit(self.req("file.delete_to_recycle_bin"))
        clock.now += 5
        self.assertEqual(dispatcher.expire_due(), 1)
        self.assertFalse(self.calls)
        self.assertEqual(self.logger.read_events()[-1].event_type, "confirmation_expired")

    def test_normal_dispatch_sweeps_many_expired_prompts_and_preserves_active_prompt(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        manager = ConfirmationManager(self.policy, ttl_seconds=5, clock=clock)
        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", self.handler("system.dark_mode"))
        handlers.register("file.delete_to_recycle_bin", self.handler("file.delete_to_recycle_bin"))
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, manager, self.logger,
                                      handlers, self.authority)
        stale = [dispatcher.submit(self.req("file.delete_to_recycle_bin", context="stale-%d" % i))
                 for i in range(20)]
        self.assertEqual(len(dispatcher._pending), 20)
        clock.now = 6.0
        active = dispatcher.submit(self.req("file.delete_to_recycle_bin", context="active"))
        self.assertEqual(active.status, "confirmation_required")
        # A normal unrelated submission is another demand-driven cleanup point.
        self.assertEqual(dispatcher.submit(self.req(context="green-after-expiry")).status, "completed")
        self.assertEqual(len(dispatcher._pending), 1)
        self.assertEqual(manager.pending_count(), 1)
        self.assertEqual(dispatcher.accept(active.prompt.handle).status, "completed")
        self.assertEqual(manager.pending_count(), 0)
        self.assertTrue(all(item.status == "confirmation_required" for item in stale))

    def test_malformed_acceptance_payloads_do_not_consume_pending_state(self):
        single = self.dispatcher.submit(self.req("file.delete_to_recycle_bin"))
        self.assertEqual(self.dispatcher.accept(single.prompt.handle, object()).error_code, "invalid_request")
        self.assertEqual(self.confirmations.pending_count(), 1)
        self.assertEqual(self.dispatcher.accept(single.prompt.handle).status, "completed")

        plan = self.dispatcher.submit_plan(ActionPlan.create((self.req("file.delete_to_recycle_bin",
                                                                       context="plan-invalid"),)))
        self.assertEqual(self.dispatcher.accept_plan(plan.prompt.handle, object()).error_code, "invalid_plan")
        self.assertEqual(len(self.confirmations._plans), 1)
        self.assertEqual(self.dispatcher.reject(plan.prompt.handle).status, "cancelled")
        self.assertEqual(len(self.confirmations._plans), 0)

    def test_execution_ready_write_precedes_final_gate_and_failure_blocks_handler(self):
        request = self.req()
        order = []
        real_ready, real_start = self.logger.record_execution_ready, self.confirmations.start_execution

        def ready(*args):
            order.append("ready")
            return real_ready(*args)

        def start(*args):
            order.append("gate")
            return real_start(*args)

        def handler(request, context):
            order.append("handler")
            return "done"

        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", handler)
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations, self.logger,
                                      handlers, self.authority)
        with mock.patch.object(self.logger, "record_execution_ready", side_effect=ready), \
                mock.patch.object(self.confirmations, "start_execution", side_effect=start):
            result = dispatcher.submit(request)
        self.assertEqual(result.status, "completed")
        self.assertEqual(order, ["ready", "gate", "handler"])

        self.calls.clear()
        with mock.patch.object(self.logger, "record_execution_ready",
                               return_value=AuditWriteResult(False, "write_failed")):
            failed = self.dispatcher.submit(request)
        self.assertEqual(failed.status, "audit_failed")
        self.assertFalse(self.calls)

    def test_execution_started_persists_handler_entry_timestamp_after_handler_returns(self):
        request = self.req(context="entry-timestamp")
        sequence = []
        real_started = self.logger.record_execution_started

        def handler(_request, _context):
            sequence.append("handler_entered")
            return "finished"

        def persist_started(*args):
            sequence.append("start_event_persisted")
            return real_started(*args)

        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", handler)
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations, self.logger,
                                      handlers, self.authority)
        handler_entry_time = time.time()
        with mock.patch("noxapp.permissions.dispatcher.time.time", return_value=handler_entry_time), \
                mock.patch.object(self.logger, "record_execution_started", side_effect=persist_started):
            result = dispatcher.submit(request)

        self.assertEqual(result.status, "completed")
        self.assertEqual(sequence, ["handler_entered", "start_event_persisted"])
        events = self.logger.read_events()
        started = next(event for event in events if event.event_type == "execution_started")
        completed = next(event for event in events if event.event_type == "execution_completed")
        self.assertAlmostEqual(datetime.fromisoformat(started.occurred_at).timestamp(), handler_entry_time, places=2)
        self.assertLessEqual(started.occurred_at, completed.occurred_at)

    def test_cancelled_expired_and_stale_final_gates_are_terminally_audited(self):
        for terminal in ("cancelled", "expired", "stale"):
            with self.subTest(terminal=terminal):
                self.calls.clear()
                request = self.req("system.dark_mode", {"dark": terminal != "stale"},
                                   context="gate-" + terminal)
                if terminal == "stale":
                    def final_gate(*_args):
                        return ConfirmationResult("stale")
                elif terminal == "expired":
                    def final_gate(*_args):
                        return ConfirmationResult("expired")
                else:
                    def final_gate(*_args):
                        return ConfirmationResult("cancelled")
                with mock.patch.object(self.confirmations, "start_execution", side_effect=final_gate):
                    result = self.dispatcher.submit(request)
                self.assertEqual(result.status, terminal)
                self.assertFalse(self.calls)
                events = self.logger.read_events()
                self.assertEqual(events[-1].event_type, "execution_" + terminal)
                self.assertEqual(events[-1].request_id, result.request_id)

    def test_retained_child_capability_leases_context_until_explicit_close(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        authority = SourceAuthority({"voice"}, context_ttl_seconds=5, max_contexts=10, clock=clock)
        voice = authority.issue("voice")
        registry = build_default_registry()
        policy = PermissionPolicy(registry, authority)
        manager = ConfirmationManager(policy, ttl_seconds=20, clock=clock)
        logger = ActionLogger(Path(self.temp.name) / "context-lease.jsonl")
        calls, retained = [], []

        def parent(_request, context):
            retained.append(context.submit_child)
            return "parent-done"

        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", parent)
        handlers.register("file.mkdir", lambda request, _context: calls.append(request.action_id) or "child-done")
        handlers.freeze()
        dispatcher = ActionDispatcher(registry, policy, manager, logger, handlers, authority)
        context_id = authority.issue_context()
        parent_request = ActionRequest("system.dark_mode", {"dark": True}, voice, context_id)
        self.assertEqual(dispatcher.submit(parent_request).status, "completed")
        clock.now = 6.0
        child_result = retained[0]("file.mkdir", {"name": "safe", "parent": "root"})
        self.assertEqual(child_result.status, "completed")
        self.assertEqual(calls, ["file.mkdir"])

        dispatcher.close_context(context_id)
        after_close = retained[0]("file.mkdir", {"name": "later", "parent": "root"})
        self.assertEqual(after_close.status, "cancelled")
        self.assertEqual(calls, ["file.mkdir"])

    def test_retained_child_capability_has_bounded_post_handler_lifetime(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        authority = SourceAuthority({"voice"}, context_ttl_seconds=5, max_contexts=2, clock=clock)
        voice = authority.issue("voice")
        registry = build_default_registry()
        policy = PermissionPolicy(registry, authority)
        manager = ConfirmationManager(policy, ttl_seconds=20, clock=clock)
        logger = ActionLogger(Path(self.temp.name) / "bounded-capability.jsonl")
        retained = []
        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", lambda _request, context:
                          retained.append(context.submit_child) or "parent-done")
        handlers.freeze()
        dispatcher = ActionDispatcher(registry, policy, manager, logger, handlers, authority)
        context_id = authority.issue_context()
        request = ActionRequest("system.dark_mode", {"dark": True}, voice, context_id)
        self.assertEqual(dispatcher.submit(request).status, "completed")

        clock.now = 24 * 60 * 60 + 1
        self.assertEqual(authority.context_count, 0)
        expired = retained[0]("file.mkdir", {"name": "late", "parent": "root"})
        self.assertEqual((expired.status, expired.error_code), ("expired", "child_capability_expired"))
        replacement_context = authority.issue_context()
        self.assertTrue(authority.recognizes_context(replacement_context))

    def _clocked_child_fixture(self, handler=None, parent_handler=None, max_contexts=8, run_parent=True):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        authority = SourceAuthority({"voice"}, context_ttl_seconds=5, max_contexts=max_contexts, clock=clock)
        voice = authority.issue("voice")
        registry = build_default_registry()
        policy = PermissionPolicy(registry, authority)
        manager = ConfirmationManager(policy, ttl_seconds=20, clock=clock)
        logger = ActionLogger(Path(self.temp.name) / ("cap-race-%s.jsonl" % time.monotonic_ns()))
        retained, calls = [], []
        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", parent_handler or (lambda _request, context:
                          retained.append(context.submit_child) or "parent-done"))
        handlers.register("file.mkdir", handler or (lambda request, _context: calls.append(request.action_id) or "child-done"))
        handlers.freeze()
        dispatcher = ActionDispatcher(registry, policy, manager, logger, handlers, authority)
        context_id = authority.issue_context()
        request = ActionRequest("system.dark_mode", {"dark": True}, voice, context_id)
        if run_parent:
            self.assertEqual(dispatcher.submit(request).status, "completed")
        return clock, authority, dispatcher, retained[0] if retained else None, calls, context_id, retained, request

    def test_child_submission_paused_before_atomic_admission_is_rejected_after_expiry(self):
        clock, _authority, _dispatcher, capability, calls, _context, _retained, _request = self._clocked_child_fixture()
        capability_object = capability.__self__._child_submission
        reached, resume = threading.Event(), threading.Event()
        lease_type = type(capability_object._lease)
        original = lease_type.begin_submission

        def paused_before_admission(lease):
            reached.set()
            self.assertTrue(resume.wait(2))
            return original(lease)

        result = []
        with mock.patch.object(lease_type, "begin_submission", paused_before_admission):
            worker = threading.Thread(target=lambda: result.append(
                capability("file.mkdir", {"name": "late", "parent": "root"})))
            worker.start()
            self.assertTrue(reached.wait(2))
            clock.now = 24 * 60 * 60
            resume.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual((result[0].status, result[0].error_code),
                         ("expired", "child_capability_expired"))
        self.assertFalse(calls)

    def test_admission_lock_winner_precedes_later_expiry_and_revocation(self):
        for mutation in ("expiry", "revocation"):
            with self.subTest(mutation=mutation):
                _clock, _authority, _dispatcher, capability, _calls, _context, _retained, _request = (
                    self._clocked_child_fixture())
                lease = capability.__self__._child_submission._lease
                worker_name = "admission-wins-" + mutation
                observed = _ObservedRLock(worker_name)
                lease._lock = observed
                result = []
                worker = threading.Thread(target=lambda: result.append(lease.begin_submission()),
                                          name=worker_name)
                worker.start()
                try:
                    self.assertTrue(observed.acquired.wait(2), "worker did not acquire admission lock")
                    # This blocks on the same lock until begin_submission has made
                    # its check-and-increment decision and released the lock.
                    if mutation == "expiry":
                        lease.expire_after(0)
                    else:
                        lease.revoke()
                finally:
                    worker.join(2)
                self.assertFalse(worker.is_alive(), "worker did not terminate")
                self.assertEqual(result, ["admitted"])
                lease.finish_submission()

    def test_expiry_and_revocation_lock_winners_deny_contending_submission(self):
        for mutation, expected in (("expiry", "expired"), ("revocation", "cancelled")):
            with self.subTest(mutation=mutation):
                clock, _authority, _dispatcher, capability, calls, _context, _retained, _request = (
                    self._clocked_child_fixture())
                lease = capability.__self__._child_submission._lease
                worker_name = "mutation-wins-" + mutation
                observed = _ObservedRLock(worker_name)
                lease._lock = observed
                result = []
                worker = threading.Thread(target=lambda: result.append(
                    capability("file.mkdir", {"name": "late", "parent": "root"})),
                    name=worker_name)
                observed.acquire()
                worker.start()
                try:
                    self.assertTrue(observed.contended.wait(2), "worker did not contend on the held lease lock")
                    self.assertFalse(observed.acquired.is_set(), "worker unexpectedly passed held lease lock")
                    if mutation == "expiry":
                        lease.expire_after(0)
                    else:
                        lease.revoke()
                finally:
                    observed.release()
                    worker.join(2)
                self.assertFalse(worker.is_alive(), "worker did not terminate")
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0].status, expected)
                self.assertFalse(calls)

    def test_context_closure_racing_before_admission_revokes_capability(self):
        _clock, _authority, dispatcher, capability, calls, context_id, _retained, _request = self._clocked_child_fixture()
        capability_object = capability.__self__._child_submission
        reached, resume, result = threading.Event(), threading.Event(), []
        lease_type = type(capability_object._lease)
        original = lease_type.begin_submission

        def paused_before_admission(lease):
            reached.set()
            self.assertTrue(resume.wait(2))
            return original(lease)

        with mock.patch.object(lease_type, "begin_submission", paused_before_admission):
            worker = threading.Thread(target=lambda: result.append(
                capability("file.mkdir", {"name": "closed", "parent": "root"})))
            worker.start()
            self.assertTrue(reached.wait(2))
            dispatcher.close_context(context_id)
            resume.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertIn(result[0].status, {"cancelled", "expired"})
        self.assertFalse(calls)

    def test_capability_release_does_not_drop_inflight_admission(self):
        entered, resume = threading.Event(), threading.Event()
        def slow_child(request, _context):
            entered.set()
            self.assertTrue(resume.wait(2))
            return request.action_id

        clock, authority, _dispatcher, capability, _calls, _context, retained, _request = self._clocked_child_fixture(slow_child)
        capability_object = capability.__self__._child_submission
        reference = weakref.ref(capability_object)
        result = []
        worker = threading.Thread(target=lambda cap=capability: result.append(
            cap("file.mkdir", {"name": "held", "parent": "root"})))
        worker.start()
        self.assertTrue(entered.wait(2))
        capability = None
        capability_object = None
        retained.clear()
        gc.collect()
        self.assertIsNotNone(reference())
        resume.set()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0].status, "completed")
        del worker
        gc.collect()
        clock.now = 6
        self.assertEqual(authority.context_count, 0)

    def test_concurrent_submissions_share_capability_without_losing_admissions(self):
        barrier = threading.Barrier(2)
        calls = []
        def concurrent_child(request, _context):
            barrier.wait(2)
            calls.append(request.action_id)
            return "child-done"

        _clock, _authority, _dispatcher, capability, _calls, _context, _retained, _request = self._clocked_child_fixture(concurrent_child)
        results = []
        workers = [threading.Thread(target=lambda name=name: results.append(capability(
            "file.mkdir", {"name": name, "parent": "root"}))) for name in ("one", "two")]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(3)
        self.assertTrue(all(not worker.is_alive() for worker in workers))
        self.assertEqual([result.status for result in results], ["completed", "completed"])
        self.assertEqual(calls, ["file.mkdir", "file.mkdir"])

    def test_capability_valid_immediately_before_and_rejected_at_expiry(self):
        clock, _authority, _dispatcher, capability, calls, _context, _retained, _request = self._clocked_child_fixture()
        clock.now = 24 * 60 * 60 - 0.001
        before = capability("file.mkdir", {"name": "before", "parent": "root"})
        clock.now = 24 * 60 * 60
        after = capability("file.mkdir", {"name": "after", "parent": "root"})
        self.assertEqual(before.status, "completed")
        self.assertEqual(after.error_code, "child_capability_expired")
        self.assertEqual(len(calls), 1)

    def test_capability_grace_starts_when_baseexception_exits_handler(self):
        retained = []
        def interrupted_parent(_request, context):
            retained.append(context.submit_child)
            raise SystemExit("test-only handler exit")

        clock, authority, dispatcher, _capability, calls, _context, retained, request = self._clocked_child_fixture(
            parent_handler=interrupted_parent, run_parent=False)
        with self.assertRaises(SystemExit):
            dispatcher.submit(request)
        self.assertEqual(len(dispatcher._confirmations._records), 0)
        clock.now = 24 * 60 * 60 + 1
        expired = retained[0]("file.mkdir", {"name": "late", "parent": "root"})
        self.assertEqual(expired.error_code, "child_capability_expired")
        self.assertFalse(calls)
        self.assertEqual(authority.context_count, 0)

    def _small_prompt_dispatcher(self, capacity, clock=time.monotonic):
        authority = SourceAuthority({"voice"}, clock=clock)
        voice = authority.issue("voice")
        registry = build_default_registry()
        policy = PermissionPolicy(registry, authority)
        manager = ConfirmationManager(policy, ttl_seconds=20, clock=clock,
                                      max_pending_prompts=capacity)
        logger = ActionLogger(Path(self.temp.name) / ("prompt-cap-%s.jsonl" % time.monotonic_ns()))
        handlers = ActionHandlerRegistry()
        handlers.register("file.delete_to_recycle_bin", lambda request, _context: request.action_id)
        handlers.register("system.dark_mode", lambda request, _context: request.action_id)
        handlers.freeze()
        dispatcher = ActionDispatcher(registry, policy, manager, logger, handlers, authority,
                                      max_pending_prompts=capacity)
        def request(index):
            return ActionRequest("file.delete_to_recycle_bin", {"path": "file-%s" % index}, voice,
                                 authority.issue_context())
        return dispatcher, manager, request

    def test_pending_prompt_capacity_admits_at_limit_and_preserves_existing_prompts(self):
        dispatcher, manager, request = self._small_prompt_dispatcher(2)
        first = dispatcher.submit(request(1))
        second = dispatcher.submit(request(2))
        rejected = dispatcher.submit(request(3))
        self.assertEqual((first.status, second.status), ("confirmation_required", "confirmation_required"))
        self.assertEqual((rejected.status, rejected.error_code), ("capacity_exhausted", "pending_prompt_capacity"))
        self.assertEqual((len(dispatcher._pending), manager.pending_count()), (2, 2))
        accepted = dispatcher.accept(first.prompt.handle)
        self.assertEqual(accepted.status, "completed")
        self.assertIn(second.prompt.handle, dispatcher._pending)

    def test_concurrent_prompt_admission_never_exceeds_capacity(self):
        dispatcher, manager, request = self._small_prompt_dispatcher(1)
        barrier = threading.Barrier(6)
        results = []
        def submit(index):
            barrier.wait(3)
            results.append(dispatcher.submit(request(index)))
        workers = [threading.Thread(target=submit, args=(index,)) for index in range(6)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(5)
        self.assertTrue(all(not worker.is_alive() for worker in workers))
        self.assertEqual(sum(result.status == "confirmation_required" for result in results), 1)
        self.assertEqual(sum(result.status == "capacity_exhausted" for result in results), 5)
        self.assertEqual((len(dispatcher._pending), manager.pending_count()), (1, 1))

    def test_expired_prompt_cleanup_allows_capacity_recovery(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now
        clock = Clock()
        dispatcher, manager, request = self._small_prompt_dispatcher(1, clock)
        first = dispatcher.submit(request(1))
        self.assertEqual(first.status, "confirmation_required")
        clock.now = 21
        second = dispatcher.submit(request(2))
        self.assertEqual(second.status, "confirmation_required")
        self.assertNotIn(first.prompt.handle, dispatcher._pending)
        self.assertEqual(manager.pending_count(), 1)

    def test_capacity_rejection_creates_no_orphan_confirmation_record(self):
        dispatcher, manager, request = self._small_prompt_dispatcher(1)
        first = dispatcher.submit(request(1))
        rejected = dispatcher.submit(request(2))
        self.assertEqual(first.status, "confirmation_required")
        self.assertEqual(rejected.status, "capacity_exhausted")
        self.assertEqual(manager.pending_count(), 1)
        self.assertEqual(len(dispatcher._pending), 1)
        self.assertEqual(dispatcher._pending_reservations, 0)
        histories = {}
        for event in dispatcher._logger.read_events():
            histories.setdefault(event.request_id, []).append(event.event_type)
        self.assertEqual(sorted(history[-1] for history in histories.values()),
                         ["confirmation_cancelled", "confirmation_requested"])

    def test_single_prompt_publication_failure_cancels_only_its_manager_record(self):
        dispatcher, manager, request = self._small_prompt_dispatcher(2)
        existing = dispatcher.submit(request(1))
        existing_handle = existing.prompt.handle
        with mock.patch.object(dispatcher, "_publish_pending_prompt",
                               side_effect=RuntimeError("injected publication failure")):
            failed = dispatcher.submit(request(2))

        self.assertEqual((failed.status, failed.error_code), ("denied", "prompt_publication_failed"))
        self.assertEqual((manager.pending_count(), len(dispatcher._pending),
                          dispatcher._pending_reservations), (1, 1, 0))
        self.assertIn(existing_handle, dispatcher._pending)

        recovered = dispatcher.submit(request(3))
        self.assertEqual(recovered.status, "confirmation_required")
        self.assertEqual(manager.pending_count(), 2)
        self.assertEqual(dispatcher.accept(existing_handle).status, "completed")

    def test_composite_prompt_publication_failure_cancels_only_its_plan(self):
        dispatcher, manager, request = self._small_prompt_dispatcher(3)
        existing = dispatcher.submit(request(1))
        existing_handle = existing.prompt.handle
        first = request(2)
        second = ActionRequest(first.action_id, {"path": "plan-second.pdf"}, first.source, first.context_id)
        plan = ActionPlan.create((first, second))

        with mock.patch.object(dispatcher, "_publish_pending_prompt",
                               side_effect=RuntimeError("injected publication failure")):
            failed = dispatcher.submit_plan(plan)

        self.assertEqual((failed.status, failed.error_code), ("denied", "prompt_publication_failed"))
        self.assertEqual((manager.pending_count(), len(manager._plans), len(dispatcher._pending),
                          dispatcher._pending_reservations), (1, 0, 1, 0))
        self.assertIn(existing_handle, dispatcher._pending)

        recovered = dispatcher.submit_plan(plan)
        self.assertEqual(recovered.status, "confirmation_required")
        self.assertEqual(len(manager._plans), 1)
        self.assertEqual(dispatcher.accept(existing_handle).status, "completed")

    def test_publication_cleanup_failure_is_reported_and_never_returns_success(self):
        dispatcher, manager, request = self._small_prompt_dispatcher(2)
        with (mock.patch.object(dispatcher, "_publish_pending_prompt",
                                side_effect=RuntimeError("injected publication failure")),
              mock.patch.object(manager, "reject", side_effect=RuntimeError("injected cleanup failure"))):
            failed = dispatcher.submit(request(1))

        self.assertEqual((failed.status, failed.error_code),
                         ("denied", "prompt_publication_cleanup_failed"))
        self.assertIn("confirmation_cleanup_failed", failed.audit_failures)
        self.assertEqual((dispatcher._pending_reservations, len(dispatcher._pending)), (0, 0))
        self.assertEqual(manager.pending_count(), 1)  # cleanup failure is explicit; token remains fail-closed

    def test_composite_publication_and_manager_cleanup_failure_is_explicit_and_isolated(self):
        dispatcher, manager, request = self._small_prompt_dispatcher(4)
        unrelated_prompt = dispatcher.submit(request(1))
        unrelated_first = request(2)
        unrelated_second = ActionRequest(unrelated_first.action_id, {"path": "unrelated-two.pdf"},
                                         unrelated_first.source, unrelated_first.context_id)
        unrelated_plan = ActionPlan.create((unrelated_first, unrelated_second))
        unrelated_plan_prompt = dispatcher.submit_plan(unrelated_plan)
        self.assertEqual((unrelated_prompt.status, unrelated_plan_prompt.status),
                         ("confirmation_required", "confirmation_required"))

        target_first = request(3)
        target_second = ActionRequest(target_first.action_id, {"path": "target-two.pdf"},
                                      target_first.source, target_first.context_id)
        target_plan = ActionPlan.create((target_first, target_second))
        real_request_plan = manager.request_plan
        created_tokens = []
        attempted_cancellations = []

        def capture_created_plan(*args, **kwargs):
            result = real_request_plan(*args, **kwargs)
            if result.status == "confirmation_required":
                created_tokens.append(result.value.token)
            return result

        def fail_cleanup(token):
            attempted_cancellations.append(token)
            raise RuntimeError("injected composite cleanup failure")

        with (mock.patch.object(dispatcher, "_publish_pending_prompt",
                                side_effect=RuntimeError("injected composite publication failure")),
              mock.patch.object(manager, "request_plan", side_effect=capture_created_plan),
              mock.patch.object(manager, "cancel_plan", side_effect=fail_cleanup)):
            failed = dispatcher.submit_plan(target_plan)

        self.assertEqual((failed.status, failed.error_code),
                         ("denied", "prompt_publication_cleanup_failed"))
        self.assertIn("confirmation_cleanup_failed", failed.audit_failures)
        self.assertEqual(len(created_tokens), 1)
        self.assertEqual(attempted_cancellations, created_tokens)

        target_token = created_tokens[0]
        unrelated_token = dispatcher._pending[unrelated_plan_prompt.prompt.handle].token
        self.assertIsNot(target_token, unrelated_token)
        self.assertIn(target_token._token_id, manager._plans)
        self.assertIs(manager._plans[target_token._token_id].token, target_token)
        self.assertIn(unrelated_token._token_id, manager._plans)
        self.assertIs(manager._plans[unrelated_token._token_id].token, unrelated_token)

        self.assertEqual(set(dispatcher._pending),
                         {unrelated_prompt.prompt.handle, unrelated_plan_prompt.prompt.handle})
        self.assertEqual(dispatcher._pending_reservations, 0)
        self.assertEqual(manager.pending_count(), 1)
        self.assertEqual(len(manager._plans), 2)  # target remains because cancel_plan raised
        self.assertEqual(self.calls, [])

    def test_confirmation_manager_also_bounds_direct_pending_prompt_requests(self):
        _dispatcher, manager, request = self._small_prompt_dispatcher(1)
        first_request = request(1)
        _decision, prompt = manager.request(first_request)
        denied, rejected_prompt = manager.request(request(2))
        self.assertIsNotNone(prompt)
        self.assertIsNone(rejected_prompt)
        self.assertEqual((denied.outcome, denied.reason), ("deny", "confirmation capacity exhausted"))
        plan_children = tuple(ActionRequest("file.delete_to_recycle_bin", {"path": "plan-%s" % index},
                                            first_request.source, first_request.context_id)
                             for index in (1, 2))
        plan_result = manager.request_plan(plan_children, "plan-fingerprint", "approve plan")
        self.assertEqual(plan_result.status, "capacity_exhausted")
        self.assertEqual(manager.pending_count(), 1)
        self.assertEqual(len(manager._plans), 0)

    def test_composite_prompt_capacity_is_shared_with_single_prompts(self):
        dispatcher, manager, request = self._small_prompt_dispatcher(1)
        existing = dispatcher.submit(request(1))
        self.assertEqual(existing.status, "confirmation_required")
        parent = dispatcher._pending[existing.prompt.handle].request
        first = ActionRequest("file.delete_to_recycle_bin", {"path": "plan-one"}, parent.source,
                              parent.context_id)
        second = ActionRequest("file.delete_to_recycle_bin", {"path": "plan-two"}, parent.source,
                               parent.context_id)
        plan = ActionPlan.create((first, second))
        result = dispatcher.submit_plan(plan)
        self.assertEqual((result.status, result.error_code), ("capacity_exhausted", "pending_prompt_capacity"))
        self.assertEqual((len(dispatcher._pending), manager.pending_count(), len(manager._plans)), (1, 1, 0))

    def test_capacity_pressure_reclaims_released_contexts_and_close_invalidates_retained_capability(self):
        class Clock:
            now = 0.0
            def __call__(self):
                return self.now

        clock = Clock()
        authority = SourceAuthority({"voice"}, context_ttl_seconds=5, max_contexts=2, clock=clock)
        voice = authority.issue("voice")
        registry = build_default_registry()
        policy = PermissionPolicy(registry, authority)
        manager = ConfirmationManager(policy, ttl_seconds=20, clock=clock)
        logger = ActionLogger(Path(self.temp.name) / "cap-capacity.jsonl")
        retained = []
        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", lambda _request, context:
                          retained.append(context.submit_child) or "parent-done")
        handlers.freeze()
        dispatcher = ActionDispatcher(registry, policy, manager, logger, handlers, authority)
        context_ids = [authority.issue_context(), authority.issue_context()]
        for context_id in context_ids:
            request = ActionRequest("system.dark_mode", {"dark": True}, voice, context_id)
            self.assertEqual(dispatcher.submit(request).status, "completed")
        with self.assertRaises(RuntimeError):
            authority.issue_context()

        retained[0] = None
        clock.now = 6
        self.assertEqual(authority.context_count, 1)
        authority.issue_context()  # capacity is available after the released capability and TTL cleanup

        self.assertEqual(dispatcher.close_context(context_ids[1]), 0)
        closed = retained[1]("file.mkdir", {"name": "closed", "parent": "root"})
        self.assertIn(closed.status, {"cancelled", "denied"})

    def test_slow_audit_write_does_not_hold_manager_lock(self):
        entered, release = threading.Event(), threading.Event()
        result = []
        real_ready = self.logger.record_execution_ready

        def slow_ready(*args):
            entered.set()
            release.wait(2)
            return real_ready(*args)

        with mock.patch.object(self.logger, "record_execution_ready", side_effect=slow_ready):
            request = self.req()
            worker = threading.Thread(target=lambda: result.append(self.dispatcher.submit(request)))
            worker.start()
            self.assertTrue(entered.wait(1))
            cancelled = []
            cancel_worker = threading.Thread(target=lambda: cancelled.append(
                self.confirmations.cancel_context(request.context_id)))
            cancel_worker.start()
            cancel_worker.join(1)
            self.assertFalse(cancel_worker.is_alive())
            release.set()
            worker.join(2)
        self.assertEqual(result[0].status, "cancelled")
        self.assertFalse(self.calls)

    def test_ui_prompt_contains_no_manager_token_or_authorization(self):
        result = self.dispatcher.submit(self.req("file.delete_to_recycle_bin"))
        self.assertEqual(result.status, "confirmation_required")
        self.assertFalse(hasattr(result.prompt, "token"))
        self.assertFalse(hasattr(result.prompt, "authorization"))

    def test_concurrent_accept_for_one_prompt_executes_once(self):
        request = self.req("file.delete_to_recycle_bin")
        prompt = self.dispatcher.submit(request)
        barrier = threading.Barrier(3)
        results = []

        def accept():
            barrier.wait()
            results.append(self.dispatcher.accept(prompt.prompt.handle, request))

        workers = [threading.Thread(target=accept), threading.Thread(target=accept)]
        for worker in workers:
            worker.start()
        barrier.wait()
        for worker in workers:
            worker.join(2)
        self.assertEqual(sum(result.status == "completed" for result in results), 1)
        self.assertEqual(len(self.calls), 1)

    def test_policy_or_registry_change_before_final_gate_prevents_execution(self):
        real_ready = self.logger.record_execution_ready

        def mutate_policy(*args):
            result = real_ready(*args)
            self.policy.bump_version()
            return result

        with mock.patch.object(self.logger, "record_execution_ready", side_effect=mutate_policy):
            result = self.dispatcher.submit(self.req())
        self.assertEqual(result.status, "stale")
        self.assertFalse(self.calls)

        def mutate_registry(*args):
            result = real_ready(*args)
            from noxapp.permissions import ActionDefinition
            self.registry.register(ActionDefinition("test.version_change", PermissionLevel.GREEN, {},
                                                    frozenset({"voice"}), lambda _p: "test"))
            return result

        with mock.patch.object(self.logger, "record_execution_ready", side_effect=mutate_registry):
            changed = self.dispatcher.submit(self.req())
        self.assertEqual(changed.status, "stale")
        self.assertFalse(self.calls)

    def test_nested_child_is_independently_authorized(self):
        def parent(_request, context):
            self.calls.append(("parent", _request.fingerprint, context.request_id))
            return context.submit_child("file.delete_to_recycle_bin", {"path": "child.pdf"})
        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", parent)
        handlers.register("file.delete_to_recycle_bin", self.handler("child"))
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations,
                                      self.logger, handlers, self.authority)
        result = dispatcher.submit(self.req())
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.value.status, "confirmation_required")
        self.assertEqual(len(self.calls), 1)

    def test_handler_context_is_immutable_and_cancelled_parent_cannot_escape(self):
        observed = []
        entered, continue_handler = threading.Event(), threading.Event()

        def parent(request, context):
            with self.assertRaises(AttributeError):
                context.context_id = self.authority.issue_context()
            with self.assertRaises(AttributeError):
                context.source = self.authority.issue("plugin")
            self.assertFalse(hasattr(context, "_dispatcher"))
            self.assertFalse(hasattr(context, "_authority"))
            entered.set()
            self.assertTrue(continue_handler.wait(2))
            observed.append(context.submit_child("file.delete_to_recycle_bin", {"path": "child.pdf"}))

        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", parent)
        handlers.register("file.delete_to_recycle_bin", self.handler("child"))
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations, self.logger,
                                      handlers, self.authority)
        request = self.req()
        results = []
        worker = threading.Thread(target=lambda: results.append(dispatcher.submit(request)))
        worker.start()
        self.assertTrue(entered.wait(1))
        dispatcher.cancel_context(request.context_id)
        continue_handler.set()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        result = results[0]
        self.assertEqual(result.status, "completed")
        self.assertEqual(observed[0].status, "cancelled")
        self.assertEqual(len(self.calls), 0)

    def test_handler_registry_has_no_public_resolution_or_replacement_route(self):
        self.assertFalse(hasattr(self.handlers, "resolve"))
        self.assertFalse(hasattr(self.handlers, "get_handler"))
        self.assertFalse(hasattr(self.handlers, "_snapshot_for_dispatcher"))
        self.assertIsNone(self.handlers._snapshot)
        with self.assertRaises(RuntimeError):
            self.handlers.register("system.dark_mode", self.handler("replacement"))

    def test_dispatcher_rejects_miswired_dependencies(self):
        foreign_registry = build_default_registry()
        with self.assertRaises(ValueError):
            ActionDispatcher(foreign_registry, self.policy, self.confirmations, self.logger,
                             self.handlers, self.authority)
        foreign_authority = SourceAuthority({"voice"})
        with self.assertRaises(ValueError):
            ActionDispatcher(self.registry, PermissionPolicy(self.registry, foreign_authority),
                             self.confirmations, self.logger, self.handlers, self.authority)
        other_policy = PermissionPolicy(self.registry, self.authority)
        with self.assertRaises(ValueError):
            ActionDispatcher(self.registry, self.policy, ConfirmationManager(other_policy), self.logger,
                             self.handlers, self.authority)

    def test_same_version_policy_registry_replacement_cannot_lower_yellow_risk(self):
        replacement = ActionRegistry((ActionDefinition(
            "file.delete_to_recycle_bin", PermissionLevel.GREEN, {"path": lambda value: isinstance(value, str)},
            frozenset({"voice"}), lambda _params: "fake deletion"),), version=self.registry.version)
        with self.assertRaises(AttributeError):
            self.policy.registry = replacement
        with self.assertRaises(AttributeError):
            self.policy._registry = replacement
        request = self.req("file.delete_to_recycle_bin")
        result = self.dispatcher.submit(request)
        self.assertEqual(result.status, "confirmation_required")
        self.assertFalse(self.calls)

        # Even a low-level mutation that bypasses the read-only property is detected at dispatch entry.
        object.__setattr__(self.policy, "_registry", replacement)
        denied = self.dispatcher.submit(request)
        self.assertEqual((denied.status, denied.error_code), ("denied", "dependency_mismatch"))
        self.assertFalse(self.calls)

    def test_handler_snapshot_cannot_be_substituted_after_authorization(self):
        request = self.req("file.delete_to_recycle_bin")
        prompt = self.dispatcher.submit(request)
        self.assertEqual(prompt.status, "confirmation_required")
        real_accept = self.confirmations.accept

        def accept_then_attempt_substitution(token, current):
            result = real_accept(token, current)
            # Simulate replacement of the registry's backing store after authorization.
            # The dispatcher already captured an immutable snapshot before this point.
            self.handlers._handlers[request.action_id] = self.handler("substitute")
            return result

        with mock.patch.object(self.confirmations, "accept", side_effect=accept_then_attempt_substitution):
            accepted = self.dispatcher.accept(prompt.prompt.handle, request)
        self.assertEqual(accepted.status, "completed")
        self.assertEqual(self.calls[0][0], "file.delete_to_recycle_bin")

    def test_plan_parameter_substitution_is_rejected(self):
        plan = ActionPlan.create((self.req("file.delete_to_recycle_bin"),))
        prompt = self.dispatcher.submit_plan(plan)
        changed = ActionPlan.create((self.req("file.delete_to_recycle_bin", {"path": "changed.pdf"}),))
        result = self.dispatcher.accept_plan(prompt.prompt.handle, changed)
        self.assertEqual(result.status, "stale")
        self.assertFalse(self.calls)

    def test_nested_yellow_child_needs_its_own_accept_and_final_gate(self):
        nested = []

        def parent(_request, context):
            nested.append(context.submit_child("file.delete_to_recycle_bin", {"path": "child.pdf"}))
            return "parent"

        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", parent)
        handlers.register("file.delete_to_recycle_bin", self.handler("child"))
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations, self.logger,
                                      handlers, self.authority)
        result = dispatcher.submit(self.req())
        self.assertEqual(result.status, "completed")
        prompt = nested[0]
        self.assertEqual(prompt.status, "confirmation_required")
        accepted = dispatcher.accept(prompt.prompt.handle)
        self.assertEqual(accepted.status, "completed")
        self.assertEqual(len(self.calls), 1)

    def test_root_cannot_fabricate_parent_attribution(self):
        forged = ActionRequest("file.delete_to_recycle_bin", {"path": "child.pdf"}, self.voice,
                               self.authority.issue_context(), "system.dark_mode",
                               "00000000-0000-0000-0000-000000000001")
        result = self.dispatcher.submit(forged)
        self.assertEqual((result.status, result.error_code), ("denied", "invalid_parent_action"))
        self.assertFalse(self.calls)

    def test_wrong_prompt_api_preserves_pending_state_and_plan_reject_is_terminal(self):
        single = self.dispatcher.submit(self.req("file.delete_to_recycle_bin"))
        self.assertEqual(self.dispatcher.accept_plan(single.prompt.handle).error_code, "wrong_prompt_type")
        self.assertEqual(self.dispatcher.reject(single.prompt.handle).status, "cancelled")
        self.assertEqual(self.dispatcher.reject(single.prompt.handle).error_code, "unknown_prompt")

        plan = self.dispatcher.submit_plan(ActionPlan.create((self.req("file.delete_to_recycle_bin"),)))
        self.assertEqual(self.dispatcher.accept(plan.prompt.handle).error_code, "wrong_prompt_type")
        rejected = self.dispatcher.reject(plan.prompt.handle)
        self.assertEqual(rejected.status, "cancelled")
        self.assertEqual(self.dispatcher.reject(plan.prompt.handle).error_code, "unknown_prompt")
        self.assertFalse(self.calls)

    def test_slow_post_gate_audit_does_not_delay_handler_entry(self):
        invoked = threading.Event()
        real_started = self.logger.record_execution_started

        def slow_started(*args):
            self.assertTrue(invoked.is_set())
            time.sleep(0.05)
            return real_started(*args)

        original = self.handler
        def tracking_handler(label):
            run = original(label)
            def invoke(request, context):
                invoked.set()
                return run(request, context)
            return invoke
        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", tracking_handler("system.dark_mode"))
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations,
                                      self.logger, handlers, self.authority)
        with mock.patch.object(self.logger, "record_execution_started", side_effect=slow_started):
            result = dispatcher.submit(self.req())
        self.assertEqual(result.status, "completed")
        self.assertTrue(invoked.is_set())

    def test_plan_acceptance_binds_order_and_authorizes_each_child(self):
        plan = ActionPlan.create((self.req(), self.req("file.delete_to_recycle_bin")))
        prompt = self.dispatcher.submit_plan(plan)
        self.assertEqual(prompt.status, "confirmation_required")
        self.assertTrue(prompt.prompt.plan)
        changed = ActionPlan.create((self.req("file.delete_to_recycle_bin"), self.req()))
        stale = self.dispatcher.accept_plan(prompt.prompt.handle, changed)
        self.assertEqual(stale.status, "stale")
        self.assertFalse(self.calls)

        plan2 = ActionPlan.create((self.req(), self.req("file.delete_to_recycle_bin")))
        prompt2 = self.dispatcher.submit_plan(plan2)
        result = self.dispatcher.accept_plan(prompt2.prompt.handle, plan2)
        self.assertEqual(result.status, "completed")
        self.assertEqual([child.action_id for child in result.children],
                         ["system.dark_mode", "file.delete_to_recycle_bin"])
        self.assertEqual(len(self.calls), 2)

    def test_red_child_denies_whole_plan_before_any_handler(self):
        plan = ActionPlan.create((self.req(), self.req("system.empty_recycle_bin")))
        result = self.dispatcher.submit_plan(plan)
        self.assertEqual(result.status, "denied")
        self.assertFalse(self.calls)

    def test_partial_plan_reports_completed_and_failed_children(self):
        def fail(_request, _context):
            raise RuntimeError("not persisted")
        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", self.handler("first"))
        handlers.register("file.delete_to_recycle_bin", fail)
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations,
                                      self.logger, handlers, self.authority)
        plan = ActionPlan.create((self.req(), self.req("file.delete_to_recycle_bin")))
        prompt = dispatcher.submit_plan(plan)
        result = dispatcher.accept_plan(prompt.prompt.handle, plan)
        self.assertEqual(result.status, "partial")
        self.assertEqual([child.status for child in result.children], ["completed", "failed"])

    def test_completion_audit_failure_is_separate_from_success(self):
        with mock.patch.object(self.logger, "record_execution_finished",
                               return_value=AuditWriteResult(False, "write_failed")):
            result = self.dispatcher.submit(self.req())
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.audit_failures, ("write_failed",))
        self.assertEqual(len(self.calls), 1)

    def test_shutdown_cancels_pending_prompt_and_denies_future_submissions(self):
        request = self.req("file.move")
        prompt = self.dispatcher.submit(request)
        self.assertEqual(prompt.status, "confirmation_required")
        context_id = request.context_id
        self.assertEqual(self.dispatcher.shutdown(), ())
        self.assertEqual(self.dispatcher.shutdown(), ())
        accepted = self.dispatcher.accept(prompt.prompt.handle)
        self.assertEqual(accepted.error_code, "dispatcher_closed")
        submitted = self.dispatcher.submit(self.req())
        self.assertEqual(submitted.error_code, "dispatcher_closed")
        self.assertFalse(self.calls)
        self.assertFalse(self.authority.recognizes_context(context_id))
        event_types = [event.event_type for event in self.logger.read_events()]
        self.assertIn("confirmation_cancelled", event_types)

    def test_handler_exception_is_terminal_and_sanitized(self):
        def fail(_request, _context):
            raise RuntimeError("secret exception contents")
        handlers = ActionHandlerRegistry()
        handlers.register("system.dark_mode", fail)
        handlers.freeze()
        dispatcher = ActionDispatcher(self.registry, self.policy, self.confirmations,
                                      self.logger, handlers, self.authority)
        result = dispatcher.submit(self.req())
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "handler_failed")
        self.assertNotIn("secret exception contents", self.logger.path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
