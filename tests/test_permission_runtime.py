import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from PyQt6.QtCore import QCoreApplication, QEvent

from noxapp.permissions.runtime import (AuditOwnershipError, AuditPathOwnership,
                                        PermissionRuntime, default_audit_path)
import noxapp.permissions.runtime as runtime_module


class AuditPathOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.audit_path = Path(self.temp.name) / "events.jsonl"

    def test_acquire_exclusive_owner_and_reacquire_after_release(self):
        first = AuditPathOwnership(self.audit_path).acquire()
        self.addCleanup(first.release)
        self.assertTrue(first.owned)
        self.assertTrue(first.lock_path.exists())
        with self.assertRaises(AuditOwnershipError):
            AuditPathOwnership(self.audit_path).acquire()
        first.release()
        self.assertFalse(first.owned)
        second = AuditPathOwnership(self.audit_path).acquire()
        self.addCleanup(second.release)
        self.assertTrue(second.owned)

    def test_lock_file_presence_without_owner_is_harmless(self):
        lock_path = self.audit_path.with_name(self.audit_path.name + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_bytes(b"stale contents are not ownership")
        owner = AuditPathOwnership(self.audit_path).acquire()
        self.addCleanup(owner.release)
        self.assertTrue(owner.owned)
        owner.release()
        self.assertEqual(lock_path.read_bytes(), b"stale contents are not ownership")
        second = AuditPathOwnership(self.audit_path).acquire()
        self.addCleanup(second.release)
        self.assertTrue(second.owned)

    @unittest.skipUnless(os.name in {"nt", "posix"}, "OS lock implementation unavailable")
    def test_second_process_cannot_own_same_audit_path(self):
        owner = AuditPathOwnership(self.audit_path).acquire()
        self.addCleanup(owner.release)
        code = (
            "import sys; from noxapp.permissions.runtime import AuditPathOwnership; "
            "from noxapp.permissions.runtime import AuditOwnershipError; "
            "p=AuditPathOwnership(sys.argv[1]); "
            "\ntry: p.acquire()\nexcept AuditOwnershipError: print('denied')\n"
            "else: print('owned'); p.release()"
        )
        denied = subprocess.run([sys.executable, "-c", code, str(self.audit_path)],
                                capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(denied.returncode, 0, denied.stderr)
        self.assertEqual(denied.stdout.strip(), "denied")
        owner.release()
        available = subprocess.run([sys.executable, "-c", code, str(self.audit_path)],
                                   capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(available.returncode, 0, available.stderr)
        self.assertEqual(available.stdout.strip(), "owned")

    def test_process_termination_releases_os_lock(self):
        code = (
            "import sys, time; from noxapp.permissions.runtime import AuditPathOwnership; "
            "owner=AuditPathOwnership(sys.argv[1]).acquire(); print('owned', flush=True); time.sleep(60)"
        )
        process = subprocess.Popen([sys.executable, "-c", code, str(self.audit_path)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        ready = threading.Event()
        output = []

        def read_ready():
            output.append(process.stdout.readline())
            ready.set()

        reader = threading.Thread(target=read_ready, daemon=True)
        reader.start()
        try:
            self.assertTrue(ready.wait(10), "owner child did not report lock acquisition")
            self.assertEqual(output[0].strip(), "owned")
        finally:
            process.terminate()
            process.wait(timeout=10)
            reader.join(timeout=1)
            process.stdout.close()
            process.stderr.close()
        owner = AuditPathOwnership(self.audit_path).acquire()
        self.addCleanup(owner.release)
        self.assertTrue(owner.owned)

    def test_unlock_failure_retains_reference_and_local_exclusion_without_claiming_owned(self):
        owner = AuditPathOwnership(self.audit_path).acquire()
        stream = owner._stream
        unlock = mock.Mock(side_effect=OSError("injected OS unlock failure"))
        close = mock.Mock(side_effect=OSError("must not close after ambiguous unlock"))
        with mock.patch.object(owner, "_unlock_stream", unlock), \
             mock.patch.object(owner, "_close_stream", close):
            with self.assertRaises(AuditOwnershipError):
                owner.release()
            self.assertEqual(owner.release_state, "UNLOCK_UNCERTAIN")
            self.assertTrue(owner.release_uncertain)
            self.assertFalse(owner.owned)
            self.assertIs(owner._stream, stream)
            self.assertIn(owner._key, owner._owned_paths)
            close.assert_not_called()
            with self.assertRaises(AuditOwnershipError):
                owner.release()
            unlock.assert_called_once()
            with self.assertRaises(AuditOwnershipError):
                AuditPathOwnership(self.audit_path).acquire()
        # The injected unlock failed before invoking the OS; restore the
        # known test state so the real lock is released for tempdir cleanup.
        owner._release_state = "OWNED"
        owner._owned = True
        owner.release()
        self.assertEqual(owner.release_state, "RELEASED")

    def test_stream_close_failure_is_uncertain_then_can_be_retried(self):
        owner = AuditPathOwnership(self.audit_path).acquire()
        close = mock.Mock(side_effect=OSError("injected stream close failure"))
        with mock.patch.object(owner, "_close_stream", close):
            with self.assertRaises(AuditOwnershipError):
                owner.release()
        self.assertEqual(owner.release_state, "CLOSE_UNCERTAIN")
        self.assertTrue(owner.release_uncertain)
        self.assertFalse(owner.owned)
        self.assertIsNotNone(owner._stream)
        self.assertIn(owner._key, owner._owned_paths)
        with self.assertRaises(AuditOwnershipError):
            AuditPathOwnership(self.audit_path).acquire()
        if os.name in {"nt", "posix"}:
            code = (
                "import sys; from noxapp.permissions.runtime import AuditPathOwnership; "
                "p=AuditPathOwnership(sys.argv[1]).acquire(); print('owned'); p.release()"
            )
            child = subprocess.run([sys.executable, "-c", code, str(self.audit_path)],
                                   capture_output=True, text=True, timeout=10, check=False)
            self.assertEqual(child.returncode, 0, child.stderr)
            self.assertEqual(child.stdout.strip(), "owned")
        owner.release()
        self.assertEqual(owner.release_state, "RELEASED")
        self.assertFalse(owner.release_uncertain)
        self.assertNotIn(owner._key, owner._owned_paths)

    def test_unlock_and_close_failures_together_do_not_discard_references(self):
        owner = AuditPathOwnership(self.audit_path).acquire()
        stream = owner._stream
        unlock = mock.Mock(side_effect=OSError("unlock failed"))
        close = mock.Mock(side_effect=OSError("close failed"))
        with mock.patch.object(owner, "_unlock_stream", unlock), \
             mock.patch.object(owner, "_close_stream", close):
            with self.assertRaises(AuditOwnershipError):
                owner.release()
            with self.assertRaises(AuditOwnershipError):
                owner.release()
        unlock.assert_called_once()
        close.assert_not_called()
        self.assertEqual(owner.release_state, "UNLOCK_UNCERTAIN")
        self.assertIs(owner._stream, stream)
        self.assertIn(owner._key, owner._owned_paths)
        owner._release_state = "OWNED"
        owner._owned = True
        owner.release()

    def test_repeated_successful_release_is_idempotent(self):
        owner = AuditPathOwnership(self.audit_path).acquire()
        owner.release()
        owner.release()
        self.assertEqual(owner.release_state, "RELEASED")
        self.assertFalse(owner.owned)

    def test_default_path_is_in_user_local_application_state(self):
        path = default_audit_path()
        if os.name == "nt":
            self.assertEqual(path.parent.name, "Nox")
            self.assertEqual(path.parent.parent, Path(os.environ["LOCALAPPDATA"]))
        else:
            self.assertIn("nox", str(path).lower())


class PermissionRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "runtime.jsonl"

    def close_runtime(self, runtime):
        runtime.request_close()
        deadline = time.monotonic() + 3
        while not runtime.closed and time.monotonic() < deadline:
            self.app.processEvents()
            threading.Event().wait(0.001)
        self.app.processEvents()
        self.assertTrue(runtime.closed, "permission runtime did not close")

    def test_runtime_builds_one_frozen_empty_handler_graph(self):
        runtime = PermissionRuntime(self.path)
        self.addCleanup(self.close_runtime, runtime)
        self.assertTrue(runtime.status.initialized)
        self.assertFalse(runtime.status.production_action_migration_complete)
        self.assertFalse(runtime.status.legacy_actions_centrally_mediated)
        self.assertFalse(runtime.status.plugins_enabled)
        self.assertFalse(hasattr(runtime, "host"))
        self.assertFalse(hasattr(runtime, "logger"))
        self.assertTrue(runtime._handlers.frozen)
        self.assertEqual(runtime._handlers.action_ids, ())
        self.assertIs(runtime._policy.registry, runtime._registry)
        self.assertIs(runtime._policy.authority, runtime._authority)
        self.assertIs(runtime._confirmations.policy, runtime._policy)
        self.assertTrue(runtime.accepting)
        self.assertFalse(hasattr(runtime, "dispatcher"))

    def test_production_runtime_has_no_supported_raw_dispatch_or_handler_route(self):
        runtime = PermissionRuntime(self.path)
        self.addCleanup(self.close_runtime, runtime)
        self.assertEqual(runtime._handlers.action_ids, ())
        self.assertFalse(hasattr(runtime, "dispatcher"))

    def test_invalid_required_dependency_fails_and_releases_lock(self):
        with mock.patch.object(runtime_module, "build_default_registry", return_value=None):
            with self.assertRaises(TypeError):
                PermissionRuntime(self.path)
        owner = AuditPathOwnership(self.path).acquire()
        self.addCleanup(owner.release)

    def test_miswired_policy_dependency_fails_and_releases_lock(self):
        from noxapp.permissions.models import SourceAuthority
        from noxapp.permissions.policy import PermissionPolicy
        other_registry = runtime_module.build_default_registry()
        other_authority = SourceAuthority({"voice"})
        foreign_policy = PermissionPolicy(other_registry, other_authority)
        with mock.patch.object(runtime_module, "PermissionPolicy", return_value=foreign_policy):
            with self.assertRaises((TypeError, ValueError)):
                PermissionRuntime(self.path)
        owner = AuditPathOwnership(self.path).acquire()
        self.addCleanup(owner.release)

    def test_shutdown_is_idempotent_and_closes_after_worker_join(self):
        runtime = PermissionRuntime(self.path)
        runtime.request_close()
        runtime.request_close()
        self.close_runtime(runtime)
        first = runtime.close_result
        self.assertIsNotNone(first)
        self.assertTrue(first.ok)
        self.assertTrue(runtime.closed)
        self.assertTrue(runtime._logger.closed)
        self.assertFalse(runtime._ownership.owned)

    def test_logger_cleanup_failure_keeps_runtime_failed_and_audit_owner_held(self):
        runtime = PermissionRuntime(self.path)
        with mock.patch.object(runtime._logger, "close", side_effect=OSError("close failed")):
            runtime.request_close()
            deadline = time.monotonic() + 3
            while not runtime.closed and time.monotonic() < deadline:
                self.app.processEvents()
                threading.Event().wait(0.001)
        self.assertFalse(runtime.closed)
        self.assertIsNone(runtime.close_result)
        self.assertTrue(runtime._ownership.owned)
        self.assertFalse(hasattr(runtime, "dispatcher"))
        # Test-only release after observing the fail-closed state; there is no
        # worker left, and the injected close failure has now been removed.
        runtime._logger.close()
        runtime._ownership.release()

    def test_constructor_logger_close_failure_retains_unresolved_runtime_and_owner(self):
        before = len(PermissionRuntime._unresolved_constructions)
        close_error = OSError("constructor rollback close failure")
        with mock.patch.object(runtime_module.PermissionRuntime, "_validate_wiring",
                               side_effect=ValueError("injected post-logger construction failure")), \
             mock.patch.object(runtime_module.ActionLogger, "close", side_effect=close_error), \
             mock.patch.object(AuditPathOwnership, "release", autospec=True) as release:
            with self.assertRaisesRegex(RuntimeError, "audit_logger_close_failed"):
                PermissionRuntime(self.path)
        self.assertEqual(len(PermissionRuntime._unresolved_constructions), before + 1)
        retained = PermissionRuntime._unresolved_constructions[-1]
        self.assertEqual(retained._construction_state, "FAILED_DRAINING")
        self.assertIn("audit_logger_close_failed", retained._construction_failures)
        self.assertFalse(retained._logger.closed)
        self.assertTrue(retained._ownership.owned)
        release.assert_not_called()
        # Recover test-owned resources using the real operations after proving
        # the rollback retained both references and did not report success.
        retained._logger.close()
        retained._ownership.release()
        with PermissionRuntime._unresolved_construction_lock:
            PermissionRuntime._unresolved_constructions.remove(retained)

    def test_constructor_without_dispatcher_closes_logger_then_releases_owner(self):
        logger = runtime_module.ActionLogger(self.path)
        with mock.patch.object(runtime_module, "ActionLogger", return_value=logger), \
             mock.patch.object(runtime_module, "ActionHandlerRegistry",
                               side_effect=RuntimeError("handler registry construction failed")), \
             mock.patch.object(runtime_module.ActionDispatcher, "shutdown") as shutdown:
            with self.assertRaisesRegex(RuntimeError, "handler registry construction failed"):
                PermissionRuntime(self.path)
        self.assertTrue(logger.closed)
        shutdown.assert_not_called()
        owner = AuditPathOwnership(self.path).acquire()
        self.addCleanup(owner.release)

    def test_corrupt_existing_audit_history_fails_startup_and_releases_lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("not-json\n", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            PermissionRuntime(self.path)
        owner = AuditPathOwnership(self.path).acquire()
        self.addCleanup(owner.release)


class _Signal:
    def __init__(self):
        self.callback = None

    def connect(self, callback):
        self.callback = callback

    def emit(self, *args):
        if self.callback:
            self.callback(*args)


class _FakeApp:
    def __init__(self):
        self.event_loop_calls = 0
        self.quit_calls = 0
        self.event_filter = None

    def setQuitOnLastWindowClosed(self, _value):
        pass

    def installEventFilter(self, event_filter):
        self.event_filter = event_filter

    def quit(self):
        self.quit_calls += 1

    def exec(self):
        self.event_loop_calls += 1
        return 0


class MainBootstrapTests(unittest.TestCase):
    def test_qt_quit_event_is_deferred_until_participant_completion(self):
        from noxapp.main import ApplicationShutdownGate

        app = _FakeApp()
        gate = ApplicationShutdownGate(app)
        completed = _Signal()
        called = []
        gate.register("fake", lambda: called.append("close"), completed)

        class QuitEvent:
            def __init__(self):
                self.accepted = False
            def type(self):
                return QEvent.Type.Quit
            def accept(self):
                self.accepted = True

        event = QuitEvent()
        self.assertTrue(gate.eventFilter(app, event))
        self.assertTrue(event.accepted)
        self.assertEqual(called, ["close"])
        self.assertEqual(app.quit_calls, 0)
        completed.emit(type("Result", (), {"ok": True, "failures": ()})())
        self.assertEqual(app.quit_calls, 1)
        gate.request_shutdown()
        self.assertEqual(app.quit_calls, 1)

    def test_shell_and_nox_close_requests_only_emit_composition_signal(self):
        from noxapp.shell import ShellMixin
        from noxapp.widget import Nox

        class Signal:
            def __init__(self):
                self.calls = 0
            def emit(self):
                self.calls += 1

        shell = type("Shell", (), {"save_state": lambda _self: None, "player": None,
                                     "wake": None, "tray": None, "quit_requested": Signal()})()
        ShellMixin.quit_app(shell)
        self.assertEqual(shell.quit_requested.calls, 1)

        nox = type("NoxStub", (), {"quit_requested": Signal()})()
        class CloseEvent:
            ignored = False
            def ignore(self):
                self.ignored = True
        event = CloseEvent()
        Nox.closeEvent(nox, event)
        self.assertTrue(event.ignored)
        self.assertEqual(nox.quit_requested.calls, 1)

    def test_runtime_failure_prevents_nox_and_event_loop(self):
        from noxapp import main
        app = _FakeApp()
        with mock.patch.object(main, "QApplication", return_value=app), \
             mock.patch.object(main, "PermissionRuntime", side_effect=OSError("unavailable")), \
             mock.patch.object(main, "Nox") as nox, \
             mock.patch.object(main.QMessageBox, "critical") as critical, \
             mock.patch.object(main.sys, "exit", side_effect=lambda code: (_ for _ in ()).throw(SystemExit(code))):
            with self.assertRaises(SystemExit) as raised:
                main.main()
        self.assertEqual(raised.exception.code, 1)
        nox.assert_not_called()
        self.assertEqual(app.event_loop_calls, 0)
        critical.assert_called_once()

    def test_nox_quit_request_routes_through_shutdown_gate(self):
        from noxapp import main
        app = _FakeApp()
        runtime = mock.Mock()
        runtime.accepting = True
        runtime.closed = False
        runtime.close_completed = _Signal()
        runtime.request_close.side_effect = lambda: runtime.close_completed.emit(
            runtime.close_result if runtime.close_result else type("Result", (), {"ok": True, "failures": ()})())
        nox = mock.Mock()
        nox.quit_requested = _Signal()
        def execute():
            app.event_loop_calls += 1
            nox.quit_requested.emit()
            return 0
        app.exec = execute
        with mock.patch.object(main, "QApplication", return_value=app), \
             mock.patch.object(main, "PermissionRuntime", return_value=runtime), \
             mock.patch.object(main, "Nox", return_value=nox) as nox_type, \
             mock.patch.object(main.sys, "exit", side_effect=lambda code: (_ for _ in ()).throw(SystemExit(code))):
            with self.assertRaises(SystemExit) as raised:
                main.main()
        self.assertEqual(raised.exception.code, 0)
        nox_type.assert_called_once_with(permission_runtime=runtime)
        nox.show.assert_called_once()
        runtime.request_close.assert_called_once()
        self.assertEqual(app.quit_calls, 1)
        self.assertEqual(app.event_loop_calls, 1)

    def test_nox_construction_failure_drains_runtime_asynchronously(self):
        from noxapp import main
        app = _FakeApp()
        runtime = mock.Mock()
        runtime.closed = False
        runtime.close_completed = _Signal()
        runtime.request_close.side_effect = lambda: runtime.close_completed.emit(
            type("Result", (), {"ok": True, "failures": ()})())
        with mock.patch.object(main, "QApplication", return_value=app), \
             mock.patch.object(main, "PermissionRuntime", return_value=runtime), \
             mock.patch.object(main, "Nox", side_effect=RuntimeError("bad injection")), \
             mock.patch.object(main.QMessageBox, "critical"), \
             mock.patch.object(main.QTimer, "singleShot", side_effect=lambda _ms, callback: callback()), \
             mock.patch.object(main.sys, "exit", side_effect=lambda code: (_ for _ in ()).throw(SystemExit(code))):
            with self.assertRaises(SystemExit) as raised:
                main.main()
        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(runtime.request_close.call_count, 1)
        self.assertEqual(app.event_loop_calls, 1)
        self.assertEqual(app.quit_calls, 1)


if __name__ == "__main__":
    unittest.main()
