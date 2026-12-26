"""Bounded, structured, redacted permission audit logging.

The logger records supplied permission lifecycle data only. It does not evaluate
policy, grant authority, approve confirmations, or invoke action handlers.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from .models import ActionRequest, PermissionDecision, PermissionLevel


EVENT_TYPES = frozenset({"requested", "confirmation_requested", "confirmation_accepted",
                         "confirmation_rejected", "confirmation_expired", "confirmation_cancelled",
                         "execution_ready", "execution_started", "execution_completed", "execution_failed",
                         "execution_cancelled", "execution_expired", "execution_stale"})
DECISION_OUTCOMES = frozenset({"allow", "confirm", "deny"})
CONFIRMATION_OUTCOMES = frozenset({"accepted", "rejected", "expired", "cancelled"})
REASON_CODES = frozenset({"policy_allowed", "confirmation_required", "policy_denied", "confirmation_accepted",
                          "confirmation_rejected", "confirmation_expired", "confirmation_cancelled",
                          "execution_ready", "execution_started", "execution_completed", "execution_failed",
                          "execution_cancelled", "execution_expired", "execution_stale"})
SOURCES = frozenset({"voice", "routine", "chain", "plugin", "internal", "undo"})
STATUSES = frozenset({"requested", "confirmation_requested", "confirmation_accepted", "confirmation_rejected",
                      "confirmation_expired", "confirmation_cancelled", "execution_started",
                      "execution_ready", "execution_completed", "execution_failed", "execution_cancelled",
                      "execution_expired", "execution_stale"})
ERROR_TYPES = frozenset({"Exception", "RuntimeError", "ValueError", "TypeError", "OSError", "IOError",
                         "TimeoutError", "PermissionError", "FileNotFoundError", "KeyError", "IndexError",
                         "AssertionError", "LookupError", "UnknownError"})
DECISION_REQUIRED_EVENTS = frozenset({"requested", "confirmation_requested", "execution_ready",
                                      "execution_started", "execution_cancelled", "execution_expired",
                                      "execution_stale"})
EVENT_REASON_CODES = {
    "requested": frozenset({"policy_allowed", "policy_denied"}),
    "confirmation_requested": frozenset({"confirmation_required"}),
    "confirmation_accepted": frozenset({"confirmation_accepted"}),
    "confirmation_rejected": frozenset({"confirmation_rejected"}),
    "confirmation_expired": frozenset({"confirmation_expired"}),
    "confirmation_cancelled": frozenset({"confirmation_cancelled"}),
    "execution_ready": frozenset({"execution_ready"}),
    "execution_started": frozenset({"execution_started"}),
    "execution_completed": frozenset({"execution_completed"}),
    "execution_failed": frozenset({"execution_failed"}),
    "execution_cancelled": frozenset({"execution_cancelled"}),
    "execution_expired": frozenset({"execution_expired"}),
    "execution_stale": frozenset({"execution_stale"}),
}
_ACTION_ID = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")
_OPAQUE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_PARAM_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_EVENT_FIELDS = frozenset({"event_id", "request_id", "request_fingerprint", "event_type", "occurred_at", "action_id", "source",
                           "context_id", "parent_action_id", "parent_request_id", "permission_level", "decision_outcome",
                           "lifecycle_status", "registry_version", "policy_version", "duration_ms",
                           "reason_code", "error_type", "redacted_parameters"})
_PREVIOUS_EVENT_FIELDS = _EVENT_FIELDS - {"parent_request_id"}
_LEGACY_EVENT_FIELDS = _PREVIOUS_EVENT_FIELDS - {"request_fingerprint"}


@dataclass(frozen=True)
class AuditWriteResult:
    ok: bool
    code: str
    request_id: str | None = None
    event_id: str | None = None


@dataclass(frozen=True)
class ActionAuditEvent:
    event_id: str
    request_id: str
    request_fingerprint: str
    event_type: str
    occurred_at: str
    action_id: str
    source: str
    context_id: str
    parent_action_id: str | None
    parent_request_id: str | None
    permission_level: str | None
    decision_outcome: str | None
    lifecycle_status: str
    registry_version: int | None
    policy_version: int | None
    duration_ms: int | None
    reason_code: str
    error_type: str | None
    redacted_parameters: tuple[str, ...]

    def to_dict(self):
        return {"event_id": self.event_id, "request_id": self.request_id,
                "request_fingerprint": self.request_fingerprint, "event_type": self.event_type,
                "occurred_at": self.occurred_at, "action_id": self.action_id, "source": self.source,
                "context_id": self.context_id, "parent_action_id": self.parent_action_id,
                "parent_request_id": self.parent_request_id,
                "permission_level": self.permission_level, "decision_outcome": self.decision_outcome,
                "lifecycle_status": self.lifecycle_status, "registry_version": self.registry_version,
                "policy_version": self.policy_version, "duration_ms": self.duration_ms,
                "reason_code": self.reason_code, "error_type": self.error_type,
                "redacted_parameters": list(self.redacted_parameters)}


class ActionLogger:
    """Thread-safe JSONL audit log with bounded retention and atomic replacement."""

    _locks_guard = threading.Lock()
    _path_locks = {}

    def __init__(self, path, max_events=5000, max_bytes=4 * 1024 * 1024, retention_seconds=90 * 86400,
                 clock=time.time):
        if isinstance(max_events, bool) or not isinstance(max_events, int) or max_events < 1:
            raise ValueError("max_events must be a positive integer")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 512:
            raise ValueError("max_bytes must be at least 512")
        if isinstance(retention_seconds, bool) or not isinstance(retention_seconds, (int, float)) or retention_seconds <= 0:
            raise ValueError("retention_seconds must be positive")
        self.path = Path(path)
        self.max_events = max_events
        self.max_bytes = max_bytes
        self.retention_seconds = float(retention_seconds)
        self._clock = clock
        self._context_authority = None
        self._action_ids = None
        self._closed = False
        key = str(self.path.resolve())
        with self._locks_guard:
            self._lock = self._path_locks.setdefault(key, threading.RLock())
        self._health = self._inspect_existing()

    def bind_controlled_metadata(self, context_authority, action_ids):
        """Bind the logger to composition-root issued contexts and registered IDs."""
        from .models import SourceAuthority
        if not isinstance(context_authority, SourceAuthority):
            raise TypeError("context authority must be a SourceAuthority")
        identifiers = frozenset(action_ids)
        if not identifiers or any(not isinstance(item, str) or not _ACTION_ID.fullmatch(item)
                                  for item in identifiers):
            raise ValueError("action identifiers must be controlled action IDs")
        with self._lock:
            if self._closed:
                raise RuntimeError("logger is closed")
            if self._context_authority is not None and self._context_authority is not context_authority:
                raise ValueError("logger is already bound to another context authority")
            if self._action_ids is not None and self._action_ids != identifiers:
                raise ValueError("logger is already bound to another action registry")
            events, code = self._read_existing()
            if code == "ok" and any(item["action_id"] not in identifiers
                                     or (item["parent_action_id"] is not None
                                         and item["parent_action_id"] not in identifiers)
                                     for item in events):
                raise ValueError("existing audit history contains unknown action identifiers")
            self._context_authority = context_authority
            self._action_ids = identifiers

    @property
    def healthy(self):
        """Whether the existing file was valid at the most recent operation."""
        return self._health == "ok"

    @property
    def closed(self):
        with self._lock:
            return self._closed

    def close(self):
        """Close logger admission after in-flight synchronous writes finish.

        Every append synchronously syncs and closes its temporary and destination
        files, so there is no persistent data handle to flush. The shared path
        lock serializes close with writes; later writes return ``logger_closed``.
        """
        with self._lock:
            self._closed = True

    def record_requested(self, request: ActionRequest, decision: PermissionDecision) -> AuditWriteResult:
        if not isinstance(request, ActionRequest) or not isinstance(decision, PermissionDecision):
            return AuditWriteResult(False, "invalid_event")
        if request.action_id != decision.action_id or request.fingerprint != decision.request_fingerprint:
            return AuditWriteResult(False, "request_decision_mismatch")
        level = decision.level.name if isinstance(decision.level, PermissionLevel) else None
        reason = {"allow": "policy_allowed", "confirm": "confirmation_required", "deny": "policy_denied"}.get(decision.outcome)
        if reason is None or level is None:
            return AuditWriteResult(False, "invalid_event")
        request_id = str(uuid.uuid4())
        event_type = "confirmation_requested" if decision.outcome == "confirm" else "requested"
        status = "confirmation_requested" if decision.outcome == "confirm" else "requested"
        try:
            event = self._event(request, request_id, event_type, reason, level, decision.outcome,
                                status, decision.registry_version, decision.policy_version)
        except (AttributeError, TypeError, ValueError, OverflowError):
            return AuditWriteResult(False, "invalid_event", request_id)
        return self._append(event, request_id)

    def record_confirmation(self, request_id: str, request: ActionRequest, outcome: str) -> AuditWriteResult:
        if not isinstance(outcome, str) or outcome not in CONFIRMATION_OUTCOMES:
            return AuditWriteResult(False, "invalid_event")
        mapping = {"accepted": ("confirmation_accepted", "confirmation_accepted"),
                   "rejected": ("confirmation_rejected", "confirmation_rejected"),
                   "expired": ("confirmation_expired", "confirmation_expired"),
                   "cancelled": ("confirmation_cancelled", "confirmation_cancelled")}
        event_type, reason = mapping[outcome]
        return self._record_lifecycle(request_id, request, event_type, reason, event_type)

    def record_execution_started(self, request_id: str, request: ActionRequest,
                                 decision: PermissionDecision,
                                 occurred_at: float | None = None) -> AuditWriteResult:
        if not isinstance(decision, PermissionDecision):
            return AuditWriteResult(False, "invalid_event")
        return self._record_lifecycle(request_id, request, "execution_started", "execution_started",
                                      "execution_started", decision=decision, occurred_at=occurred_at)

    def record_execution_ready(self, request_id: str, request: ActionRequest,
                               decision: PermissionDecision) -> AuditWriteResult:
        """Required pre-gate event. It records readiness, not handler start."""
        if not isinstance(decision, PermissionDecision):
            return AuditWriteResult(False, "invalid_event")
        return self._record_lifecycle(request_id, request, "execution_ready", "execution_ready",
                                      "execution_ready", decision=decision)

    def record_execution_aborted(self, request_id: str, request: ActionRequest,
                                 status: str, decision: PermissionDecision) -> AuditWriteResult:
        """Record a final gate that denied admission after execution_ready."""
        mapping = {"cancelled": ("execution_cancelled", "execution_cancelled"),
                   "expired": ("execution_expired", "execution_expired"),
                   "stale": ("execution_stale", "execution_stale")}
        if not isinstance(status, str) or status not in mapping or not isinstance(decision, PermissionDecision):
            return AuditWriteResult(False, "invalid_event")
        event_type, reason = mapping[status]
        return self._record_lifecycle(request_id, request, event_type, reason, event_type, decision=decision)

    def record_execution_finished(self, request_id: str, request: ActionRequest, status: str,
                                  duration_ms: int, error: BaseException | type | None = None) -> AuditWriteResult:
        if not isinstance(status, str) or status not in {"completed", "failed"}:
            return AuditWriteResult(False, "invalid_event")
        if isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or duration_ms < 0 or duration_ms > 7 * 86400 * 1000:
            return AuditWriteResult(False, "invalid_event")
        if status == "failed" and error is None:
            safe_error = "UnknownError"
        elif error is None:
            safe_error = None
        else:
            error_type = error if isinstance(error, type) else type(error)
            candidate = error_type.__name__
            safe_error = candidate if candidate in ERROR_TYPES else "UnknownError"
        event_type = "execution_completed" if status == "completed" else "execution_failed"
        reason = "execution_completed" if status == "completed" else "execution_failed"
        return self._record_lifecycle(request_id, request, event_type, reason, event_type,
                                      duration_ms=duration_ms, error_type=safe_error)

    def read_events(self) -> tuple[ActionAuditEvent, ...] | AuditWriteResult:
        """Return validated retained events, or explicit corruption/read failure."""
        with self._lock:
            events, code = self._read_existing()
            self._health = code
            if code != "ok":
                return AuditWriteResult(False, code)
            return tuple(self._decode_event(item) for item in events)

    def _record_lifecycle(self, request_id, request, event_type, reason, status, decision=None,
                          duration_ms=None, error_type=None, occurred_at=None):
        if not self._valid_uuid(request_id) or not isinstance(request, ActionRequest):
            return AuditWriteResult(False, "invalid_event")
        try:
            with self._lock:
                events, code = self._read_existing()
                self._health = code
                if code != "ok":
                    return AuditWriteResult(False, code, request_id)
                history = [event for event in events if event["request_id"] == request_id]
                if not history:
                    return AuditWriteResult(False, "unknown_request", request_id)
                first = history[0]
                if not self._same_request_metadata(first, request):
                    return AuditWriteResult(False, "request_mismatch", request_id)
                if not self._valid_transition(history, event_type):
                    return AuditWriteResult(False, "invalid_transition", request_id)
                if decision is not None and (not isinstance(decision, PermissionDecision)
                                             or decision.action_id != request.action_id
                                             or decision.request_fingerprint != request.fingerprint
                                             or decision.level.name != first["permission_level"]
                                             or decision.outcome != first["decision_outcome"]
                                             or decision.registry_version != first["registry_version"]
                                             or decision.policy_version != first["policy_version"]):
                    return AuditWriteResult(False, "request_decision_mismatch", request_id)
                event = self._event(request, request_id, event_type, reason,
                                    decision.level.name if decision else None,
                                    decision.outcome if decision else None, status,
                                    decision.registry_version if decision else None,
                                    decision.policy_version if decision else None,
                                     duration_ms=duration_ms, error_type=error_type, occurred_at=occurred_at)
                return self._append(event, request_id)
        except (AttributeError, TypeError, ValueError, OverflowError):
            return AuditWriteResult(False, "invalid_event", request_id)

    def _event(self, request, request_id, event_type, reason, level=None, outcome=None, status=None,
               registry_version=None, policy_version=None, duration_ms=None, error_type=None, occurred_at=None):
        if (self._context_authority is None
                or request.source_name not in SOURCES
                or not self._context_authority.recognizes(request.source, request.source_name)
                or not _ACTION_ID.fullmatch(request.action_id)
                or not self._valid_id(request.context_id)
                or (request.parent_action_id is not None and not _ACTION_ID.fullmatch(request.parent_action_id))
                or (request.parent_request_id is not None and not self._valid_uuid(request.parent_request_id))
                or ((request.parent_action_id is None) != (request.parent_request_id is None))):
            raise ValueError("request metadata is outside the audit schema")
        if (event_type in {"requested", "confirmation_requested"}
                and not self._context_authority.recognizes_context(request.context_id)):
            raise ValueError("context ID was not issued by the configured authority")
        if self._action_ids is None or request.action_id not in self._action_ids:
            raise ValueError("action ID is not registered")
        if request.parent_action_id is not None and request.parent_action_id not in self._action_ids:
            raise ValueError("parent action ID is not registered")
        if (event_type not in EVENT_TYPES or reason not in REASON_CODES or status not in STATUSES
                or reason not in EVENT_REASON_CODES.get(event_type, ())):
            raise ValueError("event metadata is outside the audit schema")
        timestamp = self._clock() if occurred_at is None else occurred_at
        if (isinstance(timestamp, bool) or not isinstance(timestamp, (int, float))
                or not math.isfinite(timestamp)):
            raise ValueError("event timestamp must be finite")
        redacted = tuple(sorted(key for key in request.params if isinstance(key, str) and _PARAM_KEY.fullmatch(key)))
        return ActionAuditEvent(event_id=str(uuid.uuid4()), request_id=request_id,
                                request_fingerprint=request.fingerprint, event_type=event_type,
                                 occurred_at=datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="milliseconds"),
                                action_id=request.action_id, source=request.source_name, context_id=request.context_id,
                                parent_action_id=request.parent_action_id, parent_request_id=request.parent_request_id,
                                permission_level=level,
                                decision_outcome=outcome, lifecycle_status=status,
                                registry_version=registry_version, policy_version=policy_version,
                                duration_ms=duration_ms, reason_code=reason, error_type=error_type,
                                redacted_parameters=redacted)

    @staticmethod
    def _same_request_metadata(first, request):
        return (first.get("request_fingerprint") == request.fingerprint
                and first["action_id"] == request.action_id
                and first["context_id"] == request.context_id
                and first["source"] == request.source_name
                and first["parent_action_id"] == request.parent_action_id
                and first.get("parent_request_id") == request.parent_request_id)

    @staticmethod
    def _valid_transition(history, event_type):
        previous = history[-1]["event_type"]
        if event_type == "confirmation_accepted":
            return (previous == "confirmation_requested"
                    or (previous == "requested" and history[0]["decision_outcome"] == "allow"))
        if event_type == "confirmation_rejected":
            return (previous == "confirmation_requested"
                    or (previous == "requested" and history[0]["decision_outcome"] == "allow"))
        if event_type in {"confirmation_expired", "confirmation_cancelled"}:
            return (previous in {"confirmation_requested", "confirmation_accepted"}
                    or (previous == "requested" and history[0]["decision_outcome"] == "allow"))
        if event_type == "execution_ready":
            return (previous == "confirmation_accepted"
                    or (previous == "requested" and history[0]["decision_outcome"] == "allow"))
        if event_type == "execution_started":
            return previous == "execution_ready"
        if event_type in {"execution_completed", "execution_failed"}:
            return previous == "execution_started"
        if event_type in {"execution_cancelled", "execution_expired", "execution_stale"}:
            return previous == "execution_ready"
        return False

    def _append(self, event, request_id):
        try:
            encoded = json.dumps(event.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            return AuditWriteResult(False, "invalid_event", request_id)
        if len((encoded + "\n").encode("utf-8")) > self.max_bytes:
            return AuditWriteResult(False, "event_too_large", request_id, event.event_id)
        with self._lock:
            if self._closed:
                return AuditWriteResult(False, "logger_closed", request_id, event.event_id)
            existing, code = self._read_existing()
            self._health = code
            if code != "ok":
                return AuditWriteResult(False, code, request_id, event.event_id)
            if event.parent_request_id is not None:
                parent_events = [item for item in existing if item["request_id"] == event.parent_request_id]
                if (not parent_events
                        or parent_events[0]["action_id"] != event.parent_action_id
                        or parent_events[0]["context_id"] != event.context_id
                        or parent_events[0]["source"] != event.source):
                    return AuditWriteResult(False, "invalid_parent_correlation", request_id, event.event_id)
            now = self._clock()
            retained = self._prune_expired_groups(existing, now - self.retention_seconds, request_id)
            retained.append(event.to_dict())
            retained = self._trim(retained, request_id)
            if retained is None:
                return AuditWriteResult(False, "retention_limit", request_id, event.event_id)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                fd, temp_name = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp", dir=str(self.path.parent))
                try:
                    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                        for item in retained:
                            stream.write(json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
                            stream.write("\n")
                        stream.flush()
                        os.fsync(stream.fileno())
                    try:
                        os.replace(temp_name, self.path)
                    except OSError:
                        try:
                            os.unlink(temp_name)
                        except OSError:
                            pass
                        self._health = "replace_failed"
                        return AuditWriteResult(False, "replace_failed", request_id, event.event_id)
                except Exception:
                    try:
                        os.unlink(temp_name)
                    except OSError:
                        pass
                    raise
            except Exception:
                self._health = "write_failed"
                return AuditWriteResult(False, "write_failed", request_id, event.event_id)
            self._health = "ok"
            return AuditWriteResult(True, "written", request_id, event.event_id)

    def _read_existing(self):
        if not self.path.exists():
            return [], "ok"
        try:
            data = self.path.read_bytes()
        except OSError:
            return [], "read_failed"
        if not data:
            return [], "ok"
        if not data.endswith(b"\n"):
            return [], "corrupt_log"
        events = []
        event_ids = set()
        try:
            lines = data.decode("utf-8").splitlines()
            for raw in lines:
                item = json.loads(raw)
                if not self._valid_record(item) or item["event_id"] in event_ids:
                    return [], "corrupt_log"
                event_ids.add(item["event_id"])
                events.append(item)
        except (UnicodeError, json.JSONDecodeError, TypeError, KeyError, ValueError):
            return [], "corrupt_log"
        if not self._valid_history(events):
            return [], "corrupt_log"
        return events, "ok"

    @classmethod
    def _valid_history(cls, events):
        histories = {}
        order = []
        first_positions = {}
        for position, event in enumerate(events):
            request_id = event["request_id"]
            if request_id not in histories:
                histories[request_id] = []
                order.append(request_id)
                first_positions[request_id] = position
            histories[request_id].append(event)
        for request_id in order:
            history = histories[request_id]
            first = history[0]
            if first["event_type"] not in {"requested", "confirmation_requested"}:
                return False
            has_fingerprint = "request_fingerprint" in first
            for index, event in enumerate(history):
                if (event["action_id"] != first["action_id"]
                        or event["source"] != first["source"]
                        or event["context_id"] != first["context_id"]
                        or event["parent_action_id"] != first["parent_action_id"]
                        or event.get("parent_request_id") != first.get("parent_request_id")
                        or ("request_fingerprint" in event) != has_fingerprint
                        or (has_fingerprint and event["request_fingerprint"] != first["request_fingerprint"])
                        or event["lifecycle_status"] != event["event_type"]):
                    return False
                decision_fields = ("permission_level", "decision_outcome", "registry_version", "policy_version")
                if event["event_type"] in DECISION_REQUIRED_EVENTS:
                    if any(event[field] != first[field] for field in decision_fields):
                        return False
                elif any(event[field] is not None for field in decision_fields):
                    return False
                if index and not cls._valid_transition(history[:index], event["event_type"]):
                    if has_fingerprint or not cls._valid_legacy_transition(history[:index], event["event_type"]):
                        return False
            if first["event_type"] == "confirmation_requested" and first["decision_outcome"] != "confirm":
                return False
            if first["event_type"] == "requested" and first["decision_outcome"] not in {"allow", "deny"}:
                return False
        for request_id in order:
            history = histories[request_id]
            child = history[0]
            parent_id = child.get("parent_request_id")
            if parent_id is None:
                continue
            parent_history = histories.get(parent_id)
            if (parent_id == request_id or not parent_history
                    or first_positions[parent_id] >= first_positions[request_id]
                    or parent_history[0]["action_id"] != child["parent_action_id"]
                    or parent_history[0]["context_id"] != child["context_id"]
                    or parent_history[0]["source"] != child["source"]):
                return False
        return True

    @staticmethod
    def _valid_legacy_transition(history, event_type):
        previous = history[-1]["event_type"]
        if event_type == "confirmation_accepted":
            return previous in {"confirmation_requested", "requested"}
        if event_type in {"confirmation_rejected", "confirmation_expired", "confirmation_cancelled"}:
            return previous in {"confirmation_requested", "requested"}
        if event_type == "execution_ready":
            return previous in {"requested", "confirmation_accepted"}
        if event_type == "execution_started":
            return previous in {"requested", "confirmation_accepted", "execution_ready"}
        if event_type in {"execution_completed", "execution_failed"}:
            return previous == "execution_started"
        return False

    def _valid_record(self, item):
        if not isinstance(item, dict) or frozenset(item) not in {
                _EVENT_FIELDS, _PREVIOUS_EVENT_FIELDS, _LEGACY_EVENT_FIELDS}:
            return False
        has_fingerprint = "request_fingerprint" in item
        if not all(isinstance(item[key], str) and item[key] for key in
                   ("event_id", "request_id", "event_type", "occurred_at", "action_id", "source", "context_id",
                    "lifecycle_status", "reason_code")):
            return False
        if has_fingerprint and (not isinstance(item["request_fingerprint"], str)
                                or not re.fullmatch(r"[a-f0-9]{64}", item["request_fingerprint"])):
            return False
        if (not self._valid_uuid(item["event_id"]) or not self._valid_uuid(item["request_id"])
                or not _ACTION_ID.fullmatch(item["action_id"]) or item["source"] not in SOURCES
                or not self._valid_id(item["context_id"])
                or item["event_type"] not in EVENT_TYPES
                or item["lifecycle_status"] not in STATUSES or item["reason_code"] not in REASON_CODES
                or item["reason_code"] not in EVENT_REASON_CODES.get(item["event_type"], ())):
            return False
        if item["parent_action_id"] is not None and not _ACTION_ID.fullmatch(item["parent_action_id"]):
            return False
        if "parent_request_id" in item and item["parent_request_id"] is not None \
                and not self._valid_uuid(item["parent_request_id"]):
            return False
        if "parent_request_id" in item and ((item["parent_action_id"] is None)
                                             != (item["parent_request_id"] is None)):
            return False
        if item["permission_level"] is not None and item["permission_level"] not in {level.name for level in PermissionLevel}:
            return False
        if item["decision_outcome"] is not None and item["decision_outcome"] not in DECISION_OUTCOMES:
            return False
        for field in ("registry_version", "policy_version", "duration_ms"):
            if item[field] is not None and (isinstance(item[field], bool) or not isinstance(item[field], int) or item[field] < 0):
                return False
        decision_fields = (item["permission_level"], item["decision_outcome"],
                           item["registry_version"], item["policy_version"])
        if item["event_type"] in DECISION_REQUIRED_EVENTS:
            if (item["permission_level"] not in {level.name for level in PermissionLevel}
                    or item["decision_outcome"] not in DECISION_OUTCOMES
                    or item["registry_version"] is None or item["registry_version"] < 1
                    or item["policy_version"] is None or item["policy_version"] < 1):
                return False
            if item["event_type"] == "confirmation_requested" and item["decision_outcome"] != "confirm":
                return False
            if item["event_type"] == "requested" and item["decision_outcome"] not in {"allow", "deny"}:
                return False
            if item["event_type"].startswith("execution_") and (
                    item["decision_outcome"] not in {"allow", "confirm"}
                    or item["permission_level"] == PermissionLevel.RED.name):
                return False
        elif any(value is not None for value in decision_fields):
            return False
        if item["error_type"] is not None and item["error_type"] not in ERROR_TYPES:
            return False
        if not isinstance(item["redacted_parameters"], list) or any(not isinstance(k, str) or not _PARAM_KEY.fullmatch(k)
                                                                    for k in item["redacted_parameters"]):
            return False
        try:
            occurred = datetime.fromisoformat(item["occurred_at"])
            if occurred.tzinfo is None or occurred.utcoffset() is None:
                return False
        except ValueError:
            return False
        return True

    @staticmethod
    def _event_epoch(item):
        return datetime.fromisoformat(item["occurred_at"]).timestamp()

    def _prune_expired_groups(self, events, cutoff, protected_request_id):
        expired = set()
        for request_ids, group in self._retention_components(events):
            if (protected_request_id not in request_ids
                    and max(self._event_epoch(item) for item in group) < cutoff
                    and all(self._history_terminal(items)
                            for items in self._split_component(group).values())):
                expired.update(request_ids)
        return [item for item in events if item["request_id"] not in expired]

    def _trim(self, events, protected_request_id=None):
        retained = list(events)
        while True:
            size = sum(len((json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8"))
                       for item in retained)
            if len(retained) <= self.max_events and size <= self.max_bytes:
                return retained
            removable = next((request_ids for request_ids, group in self._retention_components(retained)
                              if protected_request_id not in request_ids
                              and all(self._history_terminal(items)
                                      for items in self._split_component(group).values())), None)
            if removable is None:
                return None
            retained = [item for item in retained if item["request_id"] not in removable]

    @staticmethod
    def _split_component(events):
        grouped = {}
        for event in events:
            grouped.setdefault(event["request_id"], []).append(event)
        return grouped

    @classmethod
    def _retention_components(cls, events):
        grouped = cls._split_component(events)
        parent = {request_id: request_id for request_id in grouped}

        def root(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        for request_id, history in grouped.items():
            parent_id = history[0].get("parent_request_id")
            if parent_id in parent:
                parent[root(request_id)] = root(parent_id)
        components = {}
        for request_id, history in grouped.items():
            components.setdefault(root(request_id), (set(), []))
            components[root(request_id)][0].add(request_id)
            components[root(request_id)][1].extend(history)
        return list(components.values())

    @staticmethod
    def _history_terminal(group):
        last_type = group[-1]["event_type"]
        return (last_type in {"confirmation_rejected", "confirmation_expired", "confirmation_cancelled",
                              "execution_completed", "execution_failed", "execution_cancelled",
                              "execution_expired", "execution_stale"}
                or (len(group) == 1 and group[0]["decision_outcome"] == "deny"))

    @staticmethod
    def _valid_id(value):
        return isinstance(value, str) and _OPAQUE_ID.fullmatch(value) is not None

    @staticmethod
    def _valid_uuid(value):
        if not isinstance(value, str):
            return False
        try:
            return str(uuid.UUID(value)) == value
        except (ValueError, AttributeError):
            return False

    @staticmethod
    def _decode_event(item):
        return ActionAuditEvent(item["event_id"], item["request_id"], item.get("request_fingerprint", ""),
                                item["event_type"], item["occurred_at"],
                                item["action_id"], item["source"], item["context_id"], item["parent_action_id"],
                                item.get("parent_request_id"),
                                item["permission_level"], item["decision_outcome"], item["lifecycle_status"],
                                item["registry_version"], item["policy_version"], item["duration_ms"],
                                item["reason_code"], item["error_type"], tuple(item["redacted_parameters"]))

    def _inspect_existing(self):
        _events, code = self._read_existing()
        return code
