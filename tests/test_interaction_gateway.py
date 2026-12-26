"""Stage A only: isolated ingress composition with no registered handlers."""

from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from PyQt6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, Qt, pyqtSignal

from noxapp.permissions.confirmation import ConfirmationManager
from noxapp.permissions.dispatcher import ActionDispatcher, ActionHandlerRegistry
from noxapp.permissions.ingress import (IngressKind, InteractionGateway, InteractionSession,
                                       NoxInteractionController, ProjectCatalog, UserIntent)
from noxapp.permissions.logging import ActionLogger
from noxapp.permissions.models import PermissionLevel, SourceAuthority
from noxapp.permissions.policy import PermissionPolicy
from noxapp.permissions.qt_dispatch import DispatchCoordinator, QUEUE_CAPACITY
from noxapp.permissions.registry import ActionDefinition, ActionRegistry
from noxapp.permissions.runtime import AuditPathOwnership, PermissionRuntime


class _Clock:
    def __init__(self):
        self._now = time.monotonic()
        self._lock = threading.Lock()

    def __call__(self):
        with self._lock:
            return self._now

    def advance(self, seconds):
        with self._lock:
            self._now += seconds


class _Signals(QObject):
    typed = pyqtSignal(str)
    hold = pyqtSignal(str)
    wake = pyqtSignal(str)


class InteractionGatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "projects"
        self.root.mkdir()
        (self.root / "Alpha").mkdir()
        (self.root / "Beta").mkdir()
        self.clock = _Clock()

    def stack(self, *, per_session=4096, global_limit=65536, projects=None):
        path = self.base / "audit.jsonl"
        owner = AuditPathOwnership(path).acquire()
        logger = ActionLogger(path)
        authority = SourceAuthority({"ui", "voice"}, clock=self.clock)
        definition = ActionDefinition("project.open_code", PermissionLevel.YELLOW,
                                      {"path": lambda p: isinstance(p, str) and bool(p)},
                                      frozenset({"ui", "voice"}), lambda p: p["path"])
        registry = ActionRegistry((definition,))
        policy = PermissionPolicy(registry, authority)
        confirmations = ConfirmationManager(policy, clock=self.clock)
        handlers = ActionHandlerRegistry()
        handlers.freeze()
        dispatcher = ActionDispatcher(registry, policy, confirmations, logger, handlers, authority)
        coordinator = DispatchCoordinator(dispatcher, authority, logger, owner, clock=self.clock)
        self.addCleanup(self.close_coordinator, coordinator)
        gateway = InteractionGateway(coordinator, ProjectCatalog._for_test(self.root, projects),
                                     receipts_per_session=per_session, receipts_global=global_limit)
        ports = {kind: gateway._bind_ingress(kind) for kind in IngressKind}
        return gateway, ports, coordinator, dispatcher, authority

    def close_coordinator(self, coordinator):
        if coordinator.closed:
            return
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        coordinator.closed_signal.connect(loop.quit)
        coordinator.request_drain()
        timer.start(5000)  # Deadlock guard, not ordering.
        if not coordinator.closed:
            loop.exec()
        timer.stop()
        self.assertTrue(coordinator.closed, coordinator.snapshot())

    def wait_idle(self, coordinator):
        with coordinator._condition:
            self.assertTrue(coordinator._condition.wait_for(
                lambda: not coordinator._tasks and not coordinator._admission_reservations, timeout=5))

    def wait_retired(self, coordinator, key):
        with coordinator._condition:
            self.assertTrue(coordinator._condition.wait_for(
                lambda: key not in coordinator._ingress_sessions, timeout=5))

    @staticmethod
    def intent(name="Alpha"):
        return UserIntent("project.open_code", {"project": name})

    def test_fixed_sources_and_single_capture_per_signal_emission(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack()
        controller = NoxInteractionController(gateway)
        signals = _Signals()
        captured, requests, receipts = [], [], []
        gui_thread = threading.get_ident()
        controller.ingress_result.connect(receipts.append)
        signals.typed.connect(controller.on_typed_chat_submit, Qt.ConnectionType.DirectConnection)
        signals.hold.connect(controller.on_push_to_talk_transcript, Qt.ConnectionType.DirectConnection)
        signals.wake.connect(controller.on_wake_word_transcript, Qt.ConnectionType.DirectConnection)
        original_capture = gateway._capture

        def capture(*args):
            result = original_capture(*args)
            captured.append((threading.get_ident(), result))
            return result
        original = dispatcher.submit

        def observe(request):
            requests.append((request, threading.get_ident()))
            return original(request)

        with mock.patch.object(dispatcher, "submit", side_effect=observe), \
                mock.patch.object(gateway, "_capture", side_effect=capture):
            signals.typed.emit("open Alpha project")
            signals.hold.emit("open Alpha project")
            signals.wake.emit("open Alpha project")
            signals.typed.emit("open Alpha project")  # A distinct emission, even with identical text.
            self.wait_idle(coordinator)
        self.assertEqual(len(captured), 4)
        self.assertTrue(all(t == gui_thread for t, _ in captured))
        envelopes = [pair[0] for _, pair in captured]
        self.assertEqual(len({e.submission_key for e in envelopes}), 4)
        self.assertEqual([r.source_name for r, _ in requests], ["ui", "voice", "voice", "ui"])
        self.assertEqual(len({r.context_id for r, _ in requests}), 1)
        self.assertTrue(all(t != gui_thread for _, t in requests))
        self.assertTrue(all(pair[1].status == "admitted" for _, pair in captured))
        self.assertEqual(len(receipts), 4)
        for envelope, receipt in zip(envelopes, receipts):
            self.assertIs(controller._redeliver(envelope), receipt)
        self.assertEqual(len(requests), 4)
        controller.close()

    def test_spoofed_source_parameters_and_foreign_objects_are_denied(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack()
        session = gateway._open_interaction()
        port = ports[IngressKind.TYPED_UI]
        foreign = InteractionSession(gateway, session._key)
        self.assertFalse(hasattr(session, "submit"))
        self.assertFalse(hasattr(session, "source"))
        self.assertFalse(hasattr(session, "dispatcher"))
        self.assertEqual(port.capture_event(foreign, self.intent())[1].error_code, "session_closed")
        with mock.patch.object(dispatcher, "submit") as submit:
            for intent in (UserIntent("other.action", {"project": "Alpha"}),
                           UserIntent("project.open_code", {"project": "Alpha", "source": "voice"}),
                           UserIntent("project.open_code", {"project": 12}),
                           UserIntent("project.open_code", {"project": "../Alpha"}),
                           UserIntent("project.open_code", {"project": "voice: Alpha"})):
                envelope, receipt = port.capture_event(session, intent)
                self.assertEqual(receipt.status, "denied")
                self.assertIs(port.deliver(envelope), receipt)
            submit.assert_not_called()
        with self.assertRaises(AttributeError):
            port._source = object()
        with self.assertRaises(ValueError):
            UserIntent("project.open_code", {"project": "x" * 513})
        with self.assertRaises(ValueError):
            UserIntent("project.open_code", {"project": float("nan")})

    def test_transcript_text_cannot_change_source_and_envelope_cannot_be_forged(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack(projects={"voice ui": self.root / "Alpha"})
        session = gateway._open_interaction()
        seen = []
        original = dispatcher.submit
        with mock.patch.object(dispatcher, "submit", side_effect=lambda r: (seen.append(r), original(r))[1]):
            envelope, receipt = ports[IngressKind.WAKE_WORD].capture_event(session, self.intent("voice ui"))
            self.wait_idle(coordinator)
        self.assertEqual(receipt.status, "admitted")
        self.assertEqual(seen[0].source_name, "voice")
        forged = replace(envelope, session_generation=envelope.session_generation + 1)
        self.assertEqual(ports[IngressKind.WAKE_WORD].deliver(forged).error_code, "unknown_ingress_receipt")
        self.assertIs(ports[IngressKind.WAKE_WORD].deliver(envelope), receipt)
        with self.assertRaises(TypeError):
            envelope.intent.params["project"] = "Beta"

    def test_delivery_after_explicit_close_is_denied_while_receipt_record_is_retained(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack()
        session = gateway._open_interaction()
        port = ports[IngressKind.TYPED_UI]
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        original = dispatcher.submit

        def blocked(request):
            entered.set()
            if not release.wait(5):
                raise AssertionError("worker release not signalled")
            return original(request)

        with mock.patch.object(dispatcher, "submit", side_effect=blocked) as submit:
            envelope, receipt = port.capture_event(session, self.intent())
            self.assertEqual(receipt.status, "admitted")
            self.assertTrue(entered.wait(3))
            session.close()
            self.assertIn(session._key, coordinator._ingress_sessions)
            replay = port.deliver(envelope)
            self.assertEqual(replay.status, "denied")
            self.assertEqual(replay.error_code, "session_closed")
            self.assertIsNot(replay, receipt)
            self.assertEqual(submit.call_count, 1)
            release.set()
            self.wait_idle(coordinator)
            self.wait_retired(coordinator, session._key)

    def test_delivery_after_expiry_is_denied_while_receipt_record_is_retained(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack()
        session = gateway._open_interaction()
        port = ports[IngressKind.TYPED_UI]
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        original = dispatcher.submit

        def blocked(request):
            entered.set()
            if not release.wait(5):
                raise AssertionError("worker release not signalled")
            return original(request)

        with mock.patch.object(dispatcher, "submit", side_effect=blocked) as submit:
            envelope, receipt = port.capture_event(session, self.intent())
            self.assertEqual(receipt.status, "admitted")
            self.assertTrue(entered.wait(3))
            self.clock.advance(1800)
            self.assertIn(session._key, coordinator._ingress_sessions)
            replay = port.deliver(envelope)
            self.assertEqual(replay.status, "denied")
            self.assertEqual(replay.error_code, "session_closed")
            self.assertFalse(coordinator._ingress_sessions[session._key].open)
            self.assertEqual(submit.call_count, 1)
            release.set()
            self.wait_idle(coordinator)
            self.wait_retired(coordinator, session._key)

    def test_delivery_after_replacement_is_denied_while_old_record_is_retained(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack()
        port = ports[IngressKind.TYPED_UI]
        session = gateway._open_interaction()
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        original = dispatcher.submit

        def blocked(request):
            entered.set()
            if not release.wait(5):
                raise AssertionError("worker release not signalled")
            return original(request)

        with mock.patch.object(dispatcher, "submit", side_effect=blocked) as submit:
            envelope, receipt = port.capture_event(session, self.intent())
            self.assertEqual(receipt.status, "admitted")
            self.assertTrue(entered.wait(3))
            replacement = gateway._open_interaction(replace=session)
            self.assertNotEqual(replacement._key, session._key)
            self.assertIn(session._key, coordinator._ingress_sessions)
            replay = port.deliver(envelope)
            self.assertEqual(replay.status, "denied")
            self.assertEqual(replay.error_code, "session_closed")
            self.assertEqual(submit.call_count, 1)
            release.set()
            self.wait_idle(coordinator)
            self.wait_retired(coordinator, session._key)
            replacement.close()

    def test_valid_open_session_replay_returns_exact_receipt_without_redispatch(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack()
        session = gateway._open_interaction()
        port = ports[IngressKind.TYPED_UI]
        with mock.patch.object(dispatcher, "submit", wraps=dispatcher.submit) as submit:
            envelope, receipt = port.capture_event(session, self.intent())
            self.assertEqual(receipt.status, "admitted")
            self.wait_idle(coordinator)
            self.assertIs(port.deliver(envelope), receipt)
            self.assertIs(port.deliver(envelope), receipt)
            self.assertEqual(submit.call_count, 1)

    def test_session_reuse_replacement_and_expiry(self):
        gateway, ports, coordinator, _, authority = self.stack()
        port = ports[IngressKind.TYPED_UI]
        first = gateway._open_interaction()
        context = coordinator._ingress_sessions[first._key].context_id
        a, ra = port.capture_event(first, self.intent())
        self.wait_idle(coordinator)
        b, rb = port.capture_event(first, self.intent("Beta"))
        self.assertEqual((ra.status, rb.status), ("admitted", "admitted"))
        self.assertEqual(a.session_generation, b.session_generation)
        self.clock.advance(1799)
        third, rc = port.capture_event(first, self.intent())  # Refresh inactivity.
        self.assertEqual(rc.status, "admitted")
        self.clock.advance(1800)
        self.assertEqual(port.capture_event(first, self.intent())[1].error_code, "session_closed")
        self.wait_retired(coordinator, first._key)
        self.assertFalse(authority.recognizes_context(context))
        second = gateway._open_interaction()
        replacement = gateway._open_interaction(replace=second)
        self.assertEqual(port.capture_event(second, self.intent())[1].status, "denied")
        d, rd = port.capture_event(replacement, self.intent())
        self.assertEqual(rd.status, "admitted")
        self.assertGreater(d.session_generation, a.session_generation)
        replacement.close()
        replacement.close()
        self.wait_retired(coordinator, replacement._key)

    def test_project_resolution_rejects_ambiguity_missing_and_external(self):
        outside = self.base / "outside"
        outside.mkdir()
        catalog = ProjectCatalog._for_test(self.root, {"alpha": self.root / "Beta", "external": outside,
                                                       "missing": self.root / "missing"})
        for name in ("alpha", "external", "missing", "Alph", "", "../Alpha"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                catalog.resolve(name)
        self.assertEqual(catalog.resolve("  BETA  "), str((self.root / "Beta").resolve()))

    def test_symlink_escape_rejected(self):
        outside = self.base / "outside"
        outside.mkdir()
        try:
            (self.root / "escape").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("directory symlink creation unavailable")
        catalog = ProjectCatalog._for_test(self.root)
        with self.assertRaises(ValueError):
            catalog.resolve("escape")

    def test_canonical_resolution_outside_root_is_rejected(self):
        # Exercise the containment decision even where Windows denies symlinks.
        outside = self.base / "outside"
        outside.mkdir()
        real_resolve = Path.resolve

        def redirected(path, *args, **kwargs):
            if path == self.root / "Alpha":
                return outside
            return real_resolve(path, *args, **kwargs)

        with mock.patch.object(Path, "resolve", redirected):
            catalog = ProjectCatalog._for_test(self.root)
        with self.assertRaises(ValueError):
            catalog.resolve("Alpha")

    def test_queue_full_receipt_replay_does_not_retry(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack()
        session = gateway._open_interaction()
        port = ports[IngressKind.TYPED_UI]
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        original = dispatcher.submit

        def blocked(request):
            entered.set()
            if not release.wait(5):
                raise AssertionError("worker release not signalled")
            return original(request)

        with mock.patch.object(dispatcher, "submit", side_effect=blocked) as submit:
            _, first = port.capture_event(session, self.intent())
            self.assertEqual(first.status, "admitted")
            self.assertTrue(entered.wait(3))
            for _ in range(QUEUE_CAPACITY):
                self.assertEqual(port.capture_event(session, self.intent())[1].status, "admitted")
            envelope, full = port.capture_event(session, self.intent())
            self.assertEqual(full.status, "dispatch_queue_full")
            self.assertIsNone(full.task_key)
            release.set()
            self.wait_idle(coordinator)
            self.assertIs(port.deliver(envelope), full)
            self.assertEqual(submit.call_count, QUEUE_CAPACITY + 1)
            self.assertEqual(port.capture_event(session, self.intent())[1].status, "admitted")
            self.wait_idle(coordinator)

    def test_receipt_is_committed_before_worker_dispatch(self):
        gateway, ports, coordinator, dispatcher, _ = self.stack()
        session = gateway._open_interaction()
        observed = []
        original = dispatcher.submit

        def inspect_receipt(request):
            with coordinator._condition:
                records = tuple(coordinator._ingress_sessions[session._key].receipts.values())
                observed.extend(record.receipt for record in records)
            return original(request)

        with mock.patch.object(dispatcher, "submit", side_effect=inspect_receipt):
            envelope, receipt = ports[IngressKind.TYPED_UI].capture_event(session, self.intent())
            self.wait_idle(coordinator)
        self.assertEqual(observed, [receipt])
        self.assertIs(ports[IngressKind.TYPED_UI].deliver(envelope), receipt)

    def test_idempotency_capacity_latches_and_reclaims_after_retirement(self):
        gateway, ports, coordinator, _, _ = self.stack(per_session=2, global_limit=2)
        port = ports[IngressKind.TYPED_UI]
        first = gateway._open_interaction()
        envelope, receipt = port.capture_event(first, self.intent())
        port.capture_event(first, self.intent())
        self.assertEqual(port.capture_event(first, self.intent())[1].status, "ingress_idempotency_capacity")
        second = gateway._open_interaction()
        self.assertEqual(port.capture_event(second, self.intent())[1].status, "ingress_idempotency_capacity")
        self.assertIs(port.deliver(envelope), receipt)
        first.close()
        self.wait_retired(coordinator, first._key)
        self.assertEqual(port.capture_event(second, self.intent())[1].status, "ingress_idempotency_capacity")
        third = gateway._open_interaction()
        self.assertEqual(port.capture_event(third, self.intent())[1].status, "admitted")

    def test_close_wins_while_lease_acquisition_is_paused(self):
        gateway, ports, coordinator, dispatcher, authority = self.stack()
        session = gateway._open_interaction()
        context = coordinator._ingress_sessions[session._key].context_id
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        real_lease = authority.lease_context
        results = []

        def paused(context_id):
            entered.set()
            if not release.wait(5):
                raise AssertionError("lease release not signalled")
            return real_lease(context_id)

        with mock.patch.object(authority, "lease_context", side_effect=paused), \
                mock.patch.object(dispatcher, "submit") as submit:
            thread = threading.Thread(target=lambda: results.append(
                ports[IngressKind.TYPED_UI].capture_event(session, self.intent())))
            thread.start()
            try:
                self.assertTrue(entered.wait(3))
                session.close()
                self.assertTrue(authority.recognizes_context(context))
            finally:
                release.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(results[0][1].error_code, "session_closed")
            self.wait_retired(coordinator, session._key)
            submit.assert_not_called()

    def test_admitted_work_retains_context_until_worker_returns(self):
        gateway, ports, coordinator, dispatcher, authority = self.stack()
        session = gateway._open_interaction()
        context = coordinator._ingress_sessions[session._key].context_id
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        original = dispatcher.submit

        def blocked(request):
            entered.set()
            if not release.wait(5):
                raise AssertionError("worker release not signalled")
            return original(request)

        with mock.patch.object(dispatcher, "submit", side_effect=blocked):
            self.assertEqual(ports[IngressKind.TYPED_UI].capture_event(session, self.intent())[1].status, "admitted")
            self.assertTrue(entered.wait(3))
            session.close()
            self.assertTrue(authority.recognizes_context(context))
            self.assertEqual(ports[IngressKind.TYPED_UI].capture_event(session, self.intent())[1].status, "denied")
            release.set()
            self.wait_retired(coordinator, session._key)
        self.assertFalse(authority.recognizes_context(context))

    def test_shutdown_waits_for_ingress_lease_cleanup(self):
        gateway, ports, coordinator, _, authority = self.stack()
        session = gateway._open_interaction()
        context = coordinator._ingress_sessions[session._key].context_id
        releasing, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        real_lease = authority.lease_context

        class PausedLease:
            def __init__(self, lease):
                self.lease = lease

            def release(self):
                releasing.set()
                if not release.wait(5):
                    return False
                return self.lease.release()

        with mock.patch.object(authority, "lease_context",
                               side_effect=lambda key: PausedLease(real_lease(key))):
            self.assertEqual(ports[IngressKind.TYPED_UI].capture_event(session, self.intent())[1].status, "admitted")
            self.assertTrue(releasing.wait(3))
            coordinator.request_drain()
            self.assertEqual(coordinator.snapshot().state, "DRAINING")
            self.assertTrue(authority.recognizes_context(context))
            self.assertFalse(coordinator._logger.closed)
            self.assertTrue(coordinator._audit_ownership.owned)
            self.assertEqual(ports[IngressKind.TYPED_UI].capture_event(session, self.intent())[1].status, "denied")
            release.set()
            self.wait_retired(coordinator, session._key)
        self.close_coordinator(coordinator)

    def test_production_runtime_remains_empty(self):
        runtime = PermissionRuntime(self.base / "production-audit.jsonl")
        self.addCleanup(self.close_coordinator, runtime._coordinator)
        self.assertTrue(runtime._handlers.frozen)
        self.assertEqual(runtime._handlers.action_ids, ())
        self.assertIsNone(runtime._coordinator._ingress_owner)
        self.assertFalse(hasattr(runtime, "gateway"))
        self.assertFalse(runtime.status.production_action_migration_complete)


if __name__ == "__main__":
    unittest.main()
