"""Stage A test-composition ingress. No production composition uses this module.

The coordinator condition owns session admission, receipts and task accounting.
Ports are bound by the trusted composition, never by a widget or transcript.
This API is not a sandbox for hostile Python in the same process.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from pathlib import Path
import secrets
from types import MappingProxyType
from typing import Mapping
import weakref

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from ..config import APP_DIR
from .models import ActionRequest
from .qt_dispatch import DispatchCoordinator, IngressReceipt, _IngressAdmissionSlot, _IngressSession


SESSION_TTL_SECONDS = 30 * 60
RECEIPTS_PER_SESSION = 4096
RECEIPTS_GLOBAL = 65536
PROJECT_ACTION = "project.open_code"
MAX_PROJECT_NAME = 200


class IngressKind(str, Enum):
    TYPED_UI = "typed_ui"
    PUSH_TO_TALK = "push_to_talk"
    WAKE_WORD = "wake_word"


def _freeze(value, depth=0):
    if depth > 4:
        raise ValueError("intent_too_deep")
    if value is None or type(value) is bool:
        return value
    if type(value) is str and len(value) <= 512:
        return value
    if type(value) is int and abs(value) <= 2 ** 53:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if type(value) in (dict, MappingProxyType) and len(value) <= 16:
        if any(type(k) is not str or not k or len(k) > 32 for k in value):
            raise ValueError("invalid_intent_key")
        return MappingProxyType({k: _freeze(v, depth + 1) for k, v in value.items()})
    if type(value) in (list, tuple) and len(value) <= 16:
        return tuple(_freeze(v, depth + 1) for v in value)
    raise ValueError("invalid_intent_value")


@dataclass(frozen=True)
class UserIntent:
    action_id: str
    params: Mapping[str, object]

    def __post_init__(self):
        if type(self.action_id) is not str or len(self.action_id) > 128:
            raise ValueError("invalid_action_id")
        if type(self.params) not in (dict, MappingProxyType):
            raise ValueError("invalid_intent_params")
        object.__setattr__(self, "params", _freeze(self.params))


@dataclass(frozen=True)
class IngressEnvelope:
    submission_key: str
    session_key: str
    session_generation: int
    intent: UserIntent


@dataclass
class _ReceiptRecord:
    envelope: IngressEnvelope
    admission: _IngressAdmissionSlot

    @property
    def receipt(self):
        return self.admission.receipt


def _name(value):
    if (type(value) is not str or not value.strip() or len(value) > MAX_PROJECT_NAME
            or any(ord(c) < 32 or c in "/\\" for c in value)):
        raise ValueError("invalid_project_name")
    return " ".join(value.split()).casefold()


class ProjectCatalog:
    """Trusted preflight snapshot. Filesystem work happens at composition, not capture.

    Only the built-in root and its canonical descendants are allowed. Configured
    entries cannot expand that root. A later launch must revalidate the target.
    """

    def __init__(self, projects: Mapping[str, str | Path] | None = None):
        self._load(APP_DIR.parent, projects)

    @classmethod
    def _for_test(cls, root, projects=None):
        catalog = cls.__new__(cls)
        catalog._load(root, projects)
        return catalog

    def _load(self, root, projects):
        root = Path(root).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("invalid_project_root")
        entries = {}

        def add(name, path):
            key = _name(name)
            try:
                target = Path(path).resolve(strict=True)
                if not target.is_dir() or not target.is_relative_to(root):
                    target = None
            except (OSError, RuntimeError, TypeError, ValueError):
                target = None
            entries.setdefault(key, []).append(target)

        for child in root.iterdir():
            if child.is_dir() and not child.name.startswith((".", "_")) and child.name.lower() not in {
                    "node_modules", "__pycache__"}:
                add(child.name, child)
        if projects is not None:
            if not isinstance(projects, Mapping):
                raise ValueError("invalid_project_catalog")
            for name, path in projects.items():
                add(name, path)
        self._entries = MappingProxyType({key: tuple(values) for key, values in entries.items()})

    def resolve(self, name: str) -> str:
        matches = self._entries.get(_name(name), ())
        if len(matches) != 1 or matches[0] is None:
            raise ValueError("project_unavailable_or_ambiguous")
        return str(matches[0])


class InteractionSession:
    """Opaque lifecycle facade; it cannot select a source or submit requests."""

    __slots__ = ("_gateway", "_key", "__weakref__")

    def __init__(self, gateway, key):
        object.__setattr__(self, "_gateway", gateway)
        object.__setattr__(self, "_key", key)

    def __setattr__(self, name, value):
        raise AttributeError("InteractionSession is immutable")

    def close(self):
        """Close this interaction session to further ingress.

        This is a Gate 1 lifecycle operation only. It does not implement the
        Gate 3 context-cancellation fence or claim that running work was
        cancelled.
        """
        self._gateway._close(self)


class _BoundIngressPort:
    __slots__ = ("_gateway", "_source")

    def __init__(self, gateway, source):
        object.__setattr__(self, "_gateway", gateway)
        object.__setattr__(self, "_source", source)

    def __setattr__(self, name, value):
        raise AttributeError("ingress port is immutable")

    def capture_event(self, session: InteractionSession, intent: UserIntent):
        return self._gateway._capture(self, session, intent)

    def deliver(self, envelope: IngressEnvelope) -> IngressReceipt:
        return self._gateway._deliver(envelope)


class InteractionGateway:
    """Internal test-composition service. Never construct or bind it in production yet."""

    def __init__(self, coordinator: DispatchCoordinator, catalog: ProjectCatalog, *,
                 receipts_per_session=RECEIPTS_PER_SESSION, receipts_global=RECEIPTS_GLOBAL):
        if not isinstance(coordinator, DispatchCoordinator) or not isinstance(catalog, ProjectCatalog):
            raise TypeError("invalid_ingress_dependencies")
        # Gate 1 has no final-gate cancellation fence. Keep its test composition
        # incapable of invoking handlers until the later gates are reviewed.
        if coordinator._dispatcher._handlers.action_ids:
            raise ValueError("gate_1_requires_empty_handlers")
        for value, limit in ((receipts_per_session, RECEIPTS_PER_SESSION),
                             (receipts_global, RECEIPTS_GLOBAL)):
            if type(value) is not int or not 1 <= value <= limit:
                raise ValueError("invalid_ingress_capacity")
        self._coordinator = coordinator
        self._authority = coordinator._authority
        self._catalog = catalog
        self._per_session = receipts_per_session
        self._global = receipts_global
        self._facades = weakref.WeakValueDictionary()
        with coordinator._condition:
            if coordinator._state != "ACCEPTING" or coordinator._ingress_owner is not None:
                raise RuntimeError("ingress_unavailable")
            coordinator._ingress_owner = self
        try:
            ui = self._authority.issue("ui")
            voice = self._authority.issue("voice")
            self._ports = MappingProxyType({
                kind: _BoundIngressPort(self, ui if kind is IngressKind.TYPED_UI else voice)
                for kind in IngressKind})
        except BaseException:
            with coordinator._condition:
                coordinator._ingress_owner = None
            raise

    def _bind_ingress(self, kind: IngressKind):
        if type(kind) is not IngressKind:
            raise ValueError("invalid_ingress_kind")
        return self._ports[kind]

    def _open_interaction(self, replace: InteractionSession | None = None):
        c = self._coordinator
        with c._condition:
            old = self._lookup_locked(replace) if replace is not None else None
            if c._state != "ACCEPTING" or (replace is not None and (old is None or not c._ingress_open_locked(old))):
                raise RuntimeError("session_unavailable")
            c._ingress_opening += 1
        try:
            context = self._authority.issue_context()
        except BaseException as exc:
            with c._condition:
                c._ingress_opening -= 1
                if not (isinstance(exc, RuntimeError) and str(exc).startswith("context capacity reached")):
                    c._shutdown_unresolved = True
                    c._state = "FAILED_DRAINING"
                    c._failures.append("ingress_context_issuance_uncertain")
                c._condition.notify_all()
            raise RuntimeError("session_creation_failed") from exc
        with c._condition:
            c._ingress_generation += 1
            key = "session-" + secrets.token_urlsafe(24)
            record = _IngressSession(key, c._ingress_generation, context, c._clock() + SESSION_TTL_SECONDS)
            c._ingress_sessions[key] = record
            c._ingress_opening -= 1
            if c._state != "ACCEPTING" or (old is not None and not c._ingress_open_locked(old)):
                c._close_ingress_locked(record)
                c._condition.notify_all()
                raise RuntimeError("session_unavailable")
            if old is not None:
                c._close_ingress_locked(old)
            facade = InteractionSession(self, key)
            self._facades[key] = facade
            c._condition.notify_all()
            return facade

    def _lookup_locked(self, facade):
        if (type(facade) is not InteractionSession or facade._gateway is not self
                or self._facades.get(facade._key) is not facade):
            return None
        return self._coordinator._ingress_sessions.get(facade._key)

    def _close(self, facade):
        c = self._coordinator
        with c._condition:
            record = self._lookup_locked(facade)
            if record is not None:
                c._close_ingress_locked(record)

    def _capture(self, port, facade, intent):
        c = self._coordinator
        if port not in self._ports.values() or type(intent) is not UserIntent:
            return None, IngressReceipt(None, "denied", error_code="invalid_ingress")
        source = port._source
        if not self._authority.recognizes(source):
            return None, IngressReceipt(None, "denied", error_code="invalid_source")
        error = None
        target = None
        if intent.action_id != PROJECT_ACTION or set(intent.params) != {"project"}:
            error = "invalid_intent"
        else:
            try:
                target = self._catalog.resolve(intent.params["project"])
            except (TypeError, ValueError):
                error = "invalid_project"
        with c._condition:
            session = self._lookup_locked(facade)
            if session is None or not c._ingress_open_locked(session):
                return None, IngressReceipt(None, "denied", error_code="session_closed")
            if session.exhausted or len(session.receipts) >= self._per_session or c._ingress_receipt_count >= self._global:
                session.exhausted = True
                return None, IngressReceipt(None, "ingress_idempotency_capacity", error_code="ingress_idempotency_capacity")
            session.expires_at = c._clock() + SESSION_TTL_SECONDS
            key = "submission-" + secrets.token_urlsafe(24)
            envelope = IngressEnvelope(key, session.key, session.generation, intent)
            record = _ReceiptRecord(envelope, _IngressAdmissionSlot(key))
            session.receipts[key] = record
            c._ingress_receipt_count += 1
            if error:
                record.admission.receipt = IngressReceipt(key, "denied", error_code=error)
                return envelope, record.receipt
            try:
                request = ActionRequest(PROJECT_ACTION, {"path": target}, source, session.context_id)
            except (TypeError, ValueError, UnicodeError):
                record.admission.receipt = IngressReceipt(key, "denied", error_code="invalid_intent")
                return envelope, record.receipt
            session.captures += 1
        try:
            c._admit_request(request, session, record.admission)
        except Exception:
            # The reservation remains owned by the coordinator if admission did
            # not reach a known outcome; the finally block fails closed.
            pass
        finally:
            with c._condition:
                if record.receipt is None:
                    c._shutdown_unresolved = True
                    c._state = "FAILED_DRAINING"
                    c._failures.append("ingress_admission_unresolved")
                    record.admission.receipt = IngressReceipt(key, "denied", error_code="ingress_admission_unresolved")
                session.captures -= 1
                c._condition.notify_all()
        return envelope, record.receipt

    def _deliver(self, envelope):
        c = self._coordinator
        if type(envelope) is IngressEnvelope:
            with c._condition:
                session = c._ingress_sessions.get(envelope.session_key)
                if session is not None and session.generation == envelope.session_generation:
                    record = session.receipts.get(envelope.submission_key)
                    if record is not None and record.envelope is envelope and record.receipt is not None:
                        if c._ingress_open_locked(session):
                            return record.receipt
                        return IngressReceipt(None, "denied", error_code="session_closed")
        return IngressReceipt(None, "denied", error_code="unknown_ingress_receipt")


class NoxInteractionController(QObject):
    """Test-composition boundary for fixed-origin signals; not wired in production.

    The trusted composition connects each source to its matching slot once. A
    signal emission is a new event; redelivery must reuse its captured envelope.
    """

    ingress_result = pyqtSignal(object)

    def __init__(self, gateway: InteractionGateway, parent=None):
        super().__init__(parent)
        self._ports = {kind: gateway._bind_ingress(kind) for kind in IngressKind}
        self._session = gateway._open_interaction()
        self._last_capture = None

    def _capture_text(self, kind, text):
        # Reuse the existing command grammar without executing a Reply or action.
        # Only the project intent is recognized by this test composition.
        intent = UserIntent("unrecognized", {})
        if type(text) is str and len(text) <= 512:
            from ..commands import Commands
            from ..pc_phrases import parse_pc
            parsed = parse_pc(Commands.clean(text))
            if parsed and parsed[0] == "project":
                intent = UserIntent(PROJECT_ACTION, {"project": parsed[1]})
        envelope, receipt = self._ports[kind].capture_event(self._session, intent)
        self._last_capture = (envelope, receipt)
        self.ingress_result.emit(receipt)

    @pyqtSlot(str)
    def on_typed_chat_submit(self, text):
        self._capture_text(IngressKind.TYPED_UI, text)

    @pyqtSlot(str)
    def on_push_to_talk_transcript(self, text):
        self._capture_text(IngressKind.PUSH_TO_TALK, text)

    @pyqtSlot(str)
    def on_wake_word_transcript(self, text):
        self._capture_text(IngressKind.WAKE_WORD, text)

    def _redeliver(self, envelope):
        return self._ports[IngressKind.TYPED_UI].deliver(envelope)

    def close(self):
        self._session.close()
