"""Immutable request/decision models and trusted source identities.

These objects describe authorization. Stage 1 does not connect them to existing
action handlers, so they do not themselves execute or authorize a PC effect.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import threading
import time
import weakref
from collections import OrderedDict
from enum import IntEnum
from types import MappingProxyType
from typing import Any, Mapping


class PermissionLevel(IntEnum):
    GREEN = 0
    YELLOW = 1
    RED = 2


def _freeze(value: Any, path: str = "params") -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("%s contains a non-finite number" % path)
        return value
    if isinstance(value, Mapping):
        frozen = {}
        for key, child in value.items():
            if not isinstance(key, str):
                raise TypeError("%s keys must be strings" % path)
            frozen[key] = _freeze(child, "%s.%s" % (path, key))
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(child, "%s[%d]" % (path, i)) for i, child in enumerate(value))
    raise TypeError("%s contains unsupported value type %s" % (path, type(value).__name__))


def _canonical(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _canonical(child) for key, child in sorted(value.items())}
    if isinstance(value, tuple):
        return [_canonical(child) for child in value]
    return value


class TrustedSource:
    """Opaque source identity issued by a SourceAuthority; equality is identity-based."""

    __slots__ = ("_name", "_issuer", "_nonce", "_sealed")

    def __init__(self, name: str, issuer: object, nonce: str):
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_issuer", issuer)
        object.__setattr__(self, "_nonce", nonce)
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("TrustedSource is immutable")
        object.__setattr__(self, name, value)

    @property
    def name(self) -> str:
        return self._name

    def __repr__(self) -> str:
        return "TrustedSource(%r)" % self._name


class _ContextLease:
    """Weakly tracked reference preventing cleanup while bounded work depends on a context."""

    __slots__ = ("_clock", "_expires_at", "_revoked", "_admissions", "_lock", "__weakref__")

    def __init__(self, clock):
        self._clock = clock
        self._expires_at = None
        self._revoked = False
        self._admissions = 0
        self._lock = threading.RLock()

    @property
    def active(self):
        with self._lock:
            return not self._revoked and (self._expires_at is None or self._clock() < self._expires_at)

    @property
    def has_admissions(self):
        with self._lock:
            return self._admissions > 0

    def begin_submission(self):
        """Atomically admit one child submission before expiry or retirement."""
        with self._lock:
            if self._revoked:
                return "cancelled"
            if self._expires_at is not None and self._clock() >= self._expires_at:
                return "expired"
            self._admissions += 1
            return "admitted"

    def finish_submission(self):
        with self._lock:
            if self._admissions:
                self._admissions -= 1

    def expire_after(self, seconds):
        if (isinstance(seconds, bool) or not isinstance(seconds, (int, float))
                or not math.isfinite(seconds) or seconds < 0):
            raise ValueError("lease duration must be a non-negative number")
        with self._lock:
            if not self._revoked:
                self._expires_at = self._clock() + float(seconds)

    def revoke(self):
        with self._lock:
            self._revoked = True

    def release(self):
        """Idempotently retire this lease and acknowledge that it is inactive."""
        with self._lock:
            self._revoked = True
            return True


class _ContextLeaseAcquisitionError(RuntimeError):
    """Internal fail-closed signal retaining a possibly registered lease."""

    def __init__(self, lease):
        super().__init__("context_lease_acquisition_ambiguous")
        self.lease = lease


class SourceAuthority:
    """Issues source identities to the trusted application composition root.

    This is an integrity mechanism for supported application code, not a sandbox
    against hostile Python running in the same process.
    """

    def __init__(self, allowed_sources, context_ttl_seconds=86400.0, max_contexts=10000,
                 clock=time.monotonic):
        if (isinstance(context_ttl_seconds, bool) or not isinstance(context_ttl_seconds, (int, float))
                or context_ttl_seconds <= 0):
            raise ValueError("context_ttl_seconds must be positive")
        if isinstance(max_contexts, bool) or not isinstance(max_contexts, int) or max_contexts < 1:
            raise ValueError("max_contexts must be a positive integer")
        names = frozenset(allowed_sources)
        if any(not isinstance(name, str) or not name or not re.fullmatch(r"[a-z][a-z0-9_.-]*", name) for name in names):
            raise ValueError("source names must be non-empty lower-case identifiers")
        self._issuer = object()
        self._allowed = names
        self._issued = {}
        self._issued_contexts = OrderedDict()
        self._context_leases = {}
        self._context_ttl = float(context_ttl_seconds)
        self._max_contexts = max_contexts
        self._clock = clock
        self._lock = threading.RLock()

    def issue(self, name: str) -> TrustedSource:
        if name not in self._allowed:
            raise ValueError("unregistered source: %r" % (name,))
        source = TrustedSource(name, self._issuer, secrets.token_hex(16))
        with self._lock:
            self._issued[id(source)] = (source, name)
        return source

    def recognizes(self, source: object, expected_name: str | None = None) -> bool:
        if not isinstance(source, TrustedSource) or source._issuer is not self._issuer:
            return False
        with self._lock:
            issued = self._issued.get(id(source))
        return (issued is not None and issued[0] is source and issued[1] == source.name
                and (expected_name is None or issued[1] == expected_name))

    def issue_context(self) -> str:
        """Issue an opaque context ID for one interaction tree."""
        context_id = "ctx-" + secrets.token_urlsafe(24)
        with self._lock:
            self._prune_contexts_locked()
            if len(self._issued_contexts) >= self._max_contexts:
                raise RuntimeError("context capacity reached; close or allow abandoned contexts to expire")
            self._issued_contexts[context_id] = self._clock()
        return context_id

    def recognizes_context(self, context_id: object) -> bool:
        with self._lock:
            self._prune_contexts_locked()
            if not isinstance(context_id, str) or context_id not in self._issued_contexts:
                return False
            self._issued_contexts[context_id] = self._clock()
            self._issued_contexts.move_to_end(context_id)
            return True

    @property
    def context_count(self) -> int:
        with self._lock:
            self._prune_contexts_locked()
            return len(self._issued_contexts)

    def lease_context(self, context_id: str):
        """Retain an issued context while a confirmation or handler capability depends on it."""
        with self._lock:
            self._prune_contexts_locked()
            if context_id not in self._issued_contexts:
                return None
            lease = _ContextLease(self._clock)
            try:
                self._context_leases.setdefault(context_id, weakref.WeakSet()).add(lease)
                self._issued_contexts[context_id] = self._clock()
                self._issued_contexts.move_to_end(context_id)
            except BaseException as exc:
                # The weak-set insertion may have happened before a later local
                # bookkeeping failure. Keep the exact lease available to the
                # coordinator instead of losing uncertain ownership.
                raise _ContextLeaseAcquisitionError(lease) from exc
            return lease

    def retain_context(self, context_id: str, owner) -> bool:
        """Track a weakly referenced child capability that may outlive its handler call."""
        with self._lock:
            self._prune_contexts_locked()
            if context_id not in self._issued_contexts:
                return False
            try:
                self._context_leases.setdefault(context_id, weakref.WeakSet()).add(owner)
            except TypeError:
                return False
            self._issued_contexts[context_id] = self._clock()
            self._issued_contexts.move_to_end(context_id)
            return True

    def _prune_contexts_locked(self):
        now = self._clock()
        for context_id, last_seen in tuple(self._issued_contexts.items()):
            leases = self._context_leases.get(context_id)
            if leases:
                for lease in tuple(leases):
                    if not lease.active and not getattr(lease, "has_admissions", False):
                        leases.discard(lease)
            if now - last_seen >= self._context_ttl and not leases:
                self._issued_contexts.pop(context_id, None)
                self._context_leases.pop(context_id, None)

    def retire_context(self, context_id: str) -> bool:
        """Retire a terminal interaction context so it cannot be reused."""
        with self._lock:
            if context_id not in self._issued_contexts:
                return False
            leases = self._context_leases.get(context_id, ())
            for lease in tuple(leases):
                if isinstance(lease, _ContextLease):
                    lease.revoke()
            self._issued_contexts.pop(context_id, None)
            self._context_leases.pop(context_id, None)
            return True


class ActionRequest:
    """A frozen, fingerprintable request with an issued source identity."""

    __slots__ = ("action_id", "params", "source", "source_name", "context_id", "parent_action_id",
                 "parent_request_id",
                 "_fingerprint", "_sealed")

    def __init__(self, action_id: str, params: Mapping[str, Any], source: TrustedSource,
                 context_id: str, parent_action_id: str | None = None,
                 parent_request_id: str | None = None):
        if not isinstance(action_id, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]*", action_id):
            raise ValueError("action_id must be a lower-case dotted identifier")
        if not isinstance(params, Mapping):
            raise TypeError("params must be a mapping")
        if not isinstance(source, TrustedSource):
            raise TypeError("source must be an issued TrustedSource")
        if not isinstance(context_id, str) or not context_id.strip():
            raise ValueError("context_id must be a non-empty string")
        if parent_action_id is not None and not isinstance(parent_action_id, str):
            raise TypeError("parent_action_id must be a string or None")
        if parent_request_id is not None and not isinstance(parent_request_id, str):
            raise TypeError("parent_request_id must be a string or None")
        if parent_request_id is not None and parent_action_id is None:
            raise ValueError("parent_request_id requires parent_action_id")
        source_name = source.name
        frozen = _freeze(params)
        object.__setattr__(self, "action_id", action_id)
        object.__setattr__(self, "params", frozen)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "source_name", source_name)
        object.__setattr__(self, "context_id", context_id)
        object.__setattr__(self, "parent_action_id", parent_action_id)
        object.__setattr__(self, "parent_request_id", parent_request_id)
        data = {"action_id": action_id, "params": _canonical(frozen), "source": source_name,
                "context_id": context_id, "parent_action_id": parent_action_id,
                "parent_request_id": parent_request_id}
        object.__setattr__(self, "_fingerprint", hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest())
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("ActionRequest is immutable")
        object.__setattr__(self, name, value)

    @property
    def fingerprint(self) -> str:
        return self._fingerprint

    def __repr__(self) -> str:
        return "ActionRequest(%r, source=%r, context_id=%r)" % (self.action_id, self.source_name, self.context_id)


class PermissionDecision:
    """Policy result bound to a particular request fingerprint and registry version."""

    __slots__ = ("action_id", "level", "outcome", "reason", "request_fingerprint", "registry_version",
                 "policy_version", "confirmation_text", "_sealed")

    def __init__(self, action_id: str, level: PermissionLevel, outcome: str, reason: str,
                 request_fingerprint: str, registry_version: int, confirmation_text: str | None = None,
                 policy_version: int = 1):
        if not isinstance(level, PermissionLevel):
            raise TypeError("level must be a PermissionLevel")
        if outcome not in {"allow", "confirm", "deny"}:
            raise ValueError("invalid decision outcome")
        if outcome == "confirm" and (not isinstance(confirmation_text, str) or not confirmation_text.strip()):
            raise ValueError("confirmation decisions require confirmation text")
        if not isinstance(request_fingerprint, str) or not request_fingerprint:
            raise ValueError("request_fingerprint is required")
        if isinstance(registry_version, bool) or not isinstance(registry_version, int) or registry_version < 1:
            raise ValueError("registry_version must be a positive integer")
        if isinstance(policy_version, bool) or not isinstance(policy_version, int) or policy_version < 1:
            raise ValueError("policy_version must be a positive integer")
        for name, value in (("action_id", action_id), ("level", level), ("outcome", outcome),
                            ("reason", str(reason)), ("request_fingerprint", request_fingerprint),
                            ("registry_version", int(registry_version)), ("confirmation_text", confirmation_text)):
            object.__setattr__(self, name, value)
        object.__setattr__(self, "policy_version", policy_version)
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("PermissionDecision is immutable")
        object.__setattr__(self, name, value)

    def __repr__(self) -> str:
        return "PermissionDecision(%r, %s, %s)" % (self.action_id, self.level.name, self.outcome)
