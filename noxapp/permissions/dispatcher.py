"""Central, fake-handler-friendly execution boundary for permissioned actions."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import Callable

from .confirmation import ConfirmationManager, ConfirmationToken, PlanConfirmationToken
from .logging import ActionLogger, AuditWriteResult
from .models import ActionRequest, PermissionDecision, PermissionLevel, SourceAuthority
from .policy import PermissionPolicy
from .registry import ActionRegistry


# A retained capability may support delayed child work for this bounded grace period
# after its synchronous handler returns. While the handler is RUNNING, its lifetime
# remains tied to the active authorization instead.
CHILD_CAPABILITY_GRACE_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class DispatchPrompt:
    """UI-safe prompt handle. It contains no manager token or authorization result."""
    handle: str
    text: str
    expires_at: float
    plan: bool = False


@dataclass(frozen=True)
class DispatchResult:
    status: str
    action_id: str | None = None
    request_id: str | None = None
    permission_level: PermissionLevel | None = None
    prompt: DispatchPrompt | None = None
    value: object = None
    error_code: str | None = None
    audit_failures: tuple[str, ...] = ()
    children: tuple["DispatchResult", ...] = ()


@dataclass(frozen=True)
class ActionPlan:
    """Exact ordered set of immutable child requests."""
    requests: tuple[ActionRequest, ...]
    fingerprint: str

    @classmethod
    def create(cls, requests):
        if not isinstance(requests, (list, tuple)) or not requests:
            raise ValueError("plan requires at least one request")
        items = tuple(requests)
        if any(not isinstance(request, ActionRequest) for request in items):
            raise TypeError("plan children must be ActionRequest instances")
        if len({request.context_id for request in items}) != 1:
            raise ValueError("all plan children must share a context")
        payload = json.dumps([request.fingerprint for request in items], separators=(",", ":"))
        return cls(items, hashlib.sha256(payload.encode("ascii")).hexdigest())


class ActionHandlerRegistry:
    """Composition-root-owned action-id to handler map, frozen before dispatch."""

    def __init__(self):
        self._handlers = {}
        self._snapshot = None
        self._action_ids = ()
        self._dispatcher_bound = False
        self._frozen = False
        self._lock = threading.RLock()
        self._version = 1

    @property
    def version(self):
        with self._lock:
            return self._version

    @property
    def frozen(self):
        with self._lock:
            return self._frozen

    def register(self, action_id: str, handler: Callable[[ActionRequest, "ActionContext"], object]):
        if (not isinstance(action_id, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,127}", action_id)
                or not callable(handler)):
            raise ValueError("action_id and callable handler are required")
        with self._lock:
            if self._frozen:
                raise RuntimeError("handler registry is frozen")
            if action_id in self._handlers:
                raise ValueError("duplicate action handler: %s" % action_id)
            self._handlers[action_id] = handler
            self._version += 1

    def freeze(self):
        with self._lock:
            if self._snapshot is None:
                self._snapshot = MappingProxyType(dict(self._handlers))
                self._action_ids = tuple(self._handlers)
            self._frozen = True
            return self._version

    def supports(self, action_id):
        """Report a frozen binding without exposing the registered callable."""
        with self._lock:
            return self._frozen and action_id in self._action_ids

    @property
    def action_ids(self):
        with self._lock:
            return self._action_ids

    def _discard_frozen_handlers(self):
        """Remove callable references from the composition registry after dispatcher capture."""
        with self._lock:
            if not self._frozen:
                raise RuntimeError("handler registry is not frozen")
            if self._dispatcher_bound:
                raise RuntimeError("handler registry is already bound to a dispatcher")
            self._handlers.clear()
            self._snapshot = None
            self._dispatcher_bound = True


class ChildSubmissionCapability:
    """Restricted handler capability; accepts only a child action ID and params."""

    __slots__ = ("_submit", "_lease", "__weakref__")

    def __init__(self, submit, lease):
        if not callable(submit) or lease is None:
            raise TypeError("child submit function and context lease are required")
        object.__setattr__(self, "_submit", submit)
        object.__setattr__(self, "_lease", lease)

    def __setattr__(self, name, value):
        raise AttributeError("ChildSubmissionCapability is immutable")

    def submit(self, action_id, params):
        admission = self._lease.begin_submission()
        if admission != "admitted":
            status = "cancelled" if admission == "cancelled" else "expired"
            code = "context_cancelled" if status == "cancelled" else "child_capability_expired"
            return DispatchResult(status, action_id=action_id, error_code=code)
        try:
            return self._submit(action_id, params)
        finally:
            self._lease.finish_submission()

    def _expire_after(self, seconds):
        """Bound this capability after the handler returns; active handlers remain usable."""
        self._lease.expire_after(seconds)


class ActionContext:
    """Narrow handler context; child effects re-enter the dispatcher."""

    __slots__ = ("request_id", "context_id", "parent_action_id", "source", "_child_submission", "_cancelled_probe")

    def __init__(self, request_id, request, child_submission, cancelled_probe):
        object.__setattr__(self, "request_id", request_id)
        object.__setattr__(self, "context_id", request.context_id)
        object.__setattr__(self, "parent_action_id", request.parent_action_id)
        object.__setattr__(self, "source", request.source)
        object.__setattr__(self, "_child_submission", child_submission)
        object.__setattr__(self, "_cancelled_probe", cancelled_probe)

    def __setattr__(self, name, value):
        raise AttributeError("ActionContext is immutable")

    @property
    def cancelled(self):
        return self._cancelled_probe()

    def submit_child(self, action_id, params):
        if self.cancelled:
            return DispatchResult("cancelled", action_id=action_id, error_code="context_cancelled")
        return self._child_submission.submit(action_id, params)


@dataclass
class _PendingSingle:
    token: ConfirmationToken
    request: ActionRequest
    decision: PermissionDecision
    request_id: str
    expires_at: float


@dataclass
class _PendingPlan:
    token: PlanConfirmationToken
    plan: ActionPlan
    decisions: tuple[PermissionDecision, ...]
    request_ids: tuple[str, ...]
    expires_at: float


class ActionDispatcher:
    """The supported path from an ActionRequest to an application handler."""

    _COMPOSITION_FIELDS = frozenset({"_registry", "_policy", "_confirmations", "_logger",
                                     "_handlers", "_authority", "_handler_version", "_handler_snapshot"})

    def __setattr__(self, name, value):
        if name in self._COMPOSITION_FIELDS and hasattr(self, name):
            raise AttributeError("dispatcher composition dependencies are immutable")
        object.__setattr__(self, name, value)

    def __init__(self, registry: ActionRegistry, policy: PermissionPolicy,
                 confirmations: ConfirmationManager, logger: ActionLogger,
                 handlers: ActionHandlerRegistry, authority: SourceAuthority,
                 max_pending_prompts: int = 1024):
        if not all((isinstance(registry, ActionRegistry), isinstance(policy, PermissionPolicy),
                    isinstance(confirmations, ConfirmationManager), isinstance(logger, ActionLogger),
                    isinstance(handlers, ActionHandlerRegistry), isinstance(authority, SourceAuthority))):
            raise TypeError("dispatcher dependencies have invalid types")
        if (isinstance(max_pending_prompts, bool) or not isinstance(max_pending_prompts, int)
                or max_pending_prompts < 1):
            raise ValueError("max_pending_prompts must be a positive integer")
        if not handlers.frozen:
            raise ValueError("handler registry must be frozen before dispatcher creation")
        if handlers._dispatcher_bound or handlers._snapshot is None:
            raise ValueError("handler registry snapshot is unavailable")
        if policy.registry is not registry or policy.authority is not authority:
            raise ValueError("dispatcher registry and authority must match the policy dependencies")
        if confirmations.policy is not policy:
            raise ValueError("confirmation manager must use the dispatcher policy")
        known_actions = {definition.action_id for definition in registry.definitions()}
        if any(action_id not in known_actions for action_id in handlers.action_ids):
            raise ValueError("handler registry contains an unknown action id")
        handler_version = handlers.version
        handler_snapshot = MappingProxyType(dict(handlers._snapshot))
        handlers._discard_frozen_handlers()
        self._registry, self._policy, self._confirmations = registry, policy, confirmations
        self._logger, self._handlers, self._authority = logger, handlers, authority
        self._handler_version, self._handler_snapshot = handler_version, handler_snapshot
        logger.bind_controlled_metadata(authority, known_actions)
        self._pending = {}
        self._pending_reservations = 0
        self._max_pending_prompts = max_pending_prompts
        self._closed = False
        self._active_context_counts = {}
        self._lock = threading.RLock()

    def submit(self, request: ActionRequest) -> DispatchResult:
        with self._lock:
            if self._closed:
                return DispatchResult("denied", action_id=getattr(request, "action_id", None),
                                      error_code="dispatcher_closed")
        self._sweep_expired_prompts()
        return self._submit(request)

    def _submit_child(self, parent_request, parent_request_id, action_id, params):
        if self._confirmations.context_cancelled(parent_request.context_id):
            return DispatchResult("cancelled", action_id=action_id, error_code="context_cancelled")
        child = ActionRequest(action_id, params, parent_request.source, parent_request.context_id,
                              parent_request.action_id, parent_request_id)
        return self._submit(child, parent_request, parent_request_id)

    def _submit(self, request: ActionRequest, parent_request=None, parent_request_id=None) -> DispatchResult:
        with self._lock:
            if self._closed:
                return DispatchResult("denied", action_id=getattr(request, "action_id", None),
                                      error_code="dispatcher_closed")
        if not isinstance(request, ActionRequest):
            return DispatchResult("denied", error_code="invalid_request")
        if not self._dependencies_current():
            return DispatchResult("denied", request.action_id, error_code="dependency_mismatch")
        if request.parent_action_id is not None:
            if (not isinstance(parent_request, ActionRequest)
                    or not isinstance(parent_request_id, str)
                    or request.parent_action_id != parent_request.action_id
                    or request.parent_request_id != parent_request_id
                    or request.context_id != parent_request.context_id
                    or request.source is not parent_request.source
                    or request.source_name != parent_request.source_name):
                return DispatchResult("denied", action_id=request.action_id, error_code="invalid_parent_action")
        elif parent_request is not None or parent_request_id is not None or request.parent_request_id is not None:
            return DispatchResult("denied", action_id=request.action_id, error_code="invalid_parent_action")
        if not self._authority.recognizes(request.source, request.source_name):
            return DispatchResult("denied", action_id=request.action_id, error_code="untrusted_source")
        if not self._authority.recognizes_context(request.context_id):
            return DispatchResult("denied", action_id=request.action_id, error_code="untrusted_context")
        if request.parent_action_id is not None and request.parent_action_id not in {
                definition.action_id for definition in self._registry.definitions()}:
            return DispatchResult("denied", action_id=request.action_id, error_code="invalid_parent_action")
        try:
            decision = self._policy.decide(request)
        except Exception:
            return DispatchResult("denied", request.action_id, error_code="policy_error")
        if not self._dependencies_current():
            return DispatchResult("denied", request.action_id, error_code="dependency_mismatch")
        written = self._safe_audit("record_requested", request, decision)
        if decision.outcome == "deny":
            return DispatchResult("denied", request.action_id, written.request_id, decision.level,
                                  error_code="policy_denied" if written.ok else "policy_denied_audit_failed")
        if not written.ok:
            return DispatchResult("audit_failed", request.action_id, permission_level=decision.level,
                                  error_code=written.code)
        handler = self._handler_snapshot.get(request.action_id)
        if handler is None:
            return DispatchResult("handler_unavailable", request.action_id, written.request_id,
                                  decision.level, error_code="handler_unavailable")
        if decision.outcome == "confirm":
            if not self._reserve_pending_prompt():
                audits = self._audit_confirmation_outcome((request,), (written.request_id,), "cancelled")
                return DispatchResult("capacity_exhausted", request.action_id, written.request_id, decision.level,
                                      error_code="pending_prompt_capacity",
                                      audit_failures=tuple(item.code for item in audits if not item.ok))
            reserved = True
            prompt = None
            try:
                try:
                    current, prompt = self._confirmations.request(request)
                except Exception:
                    self._audit_confirmation_outcome((request,), (written.request_id,), "cancelled")
                    return DispatchResult("denied", request.action_id, written.request_id, decision.level,
                                          error_code="authorization_error")
                if (prompt is None and isinstance(current, PermissionDecision)
                        and current.reason == "confirmation capacity exhausted"):
                    self._audit_confirmation_outcome((request,), (written.request_id,), "cancelled")
                    return DispatchResult("capacity_exhausted", request.action_id, written.request_id,
                                          decision.level, error_code="pending_prompt_capacity")
                if prompt is None or not self._same_decision(current, decision):
                    if prompt is not None:
                        self._confirmations.reject(prompt.token)
                    self._audit_confirmation_outcome((request,), (written.request_id,), "cancelled")
                    return DispatchResult("stale", request.action_id, written.request_id, decision.level,
                                          error_code="authorization_changed")
                handle = secrets.token_urlsafe(24)
                try:
                    self._publish_pending_prompt(handle, _PendingSingle(
                        prompt.token, request, decision, written.request_id, prompt.expires_at))
                except Exception:
                    cleanup_ok = self._cancel_unpublished_single_prompt(prompt.token)
                    audits = self._audit_confirmation_outcome((request,), (written.request_id,), "cancelled")
                    failures = tuple(item.code for item in audits if not item.ok)
                    if not cleanup_ok:
                        failures += ("confirmation_cleanup_failed",)
                    return DispatchResult("denied", request.action_id, written.request_id, decision.level,
                                          error_code=("prompt_publication_failed" if cleanup_ok
                                                      else "prompt_publication_cleanup_failed"),
                                          audit_failures=failures)
                reserved = False
                return DispatchResult("confirmation_required", request.action_id, written.request_id,
                                      decision.level, DispatchPrompt(handle, prompt.text, prompt.expires_at))
            finally:
                if reserved:
                    self._release_pending_prompt_reservation()
        try:
            immediate = self._confirmations.authorize_green(request)
        except Exception:
            return DispatchResult("denied", request.action_id, written.request_id, decision.level,
                                  error_code="authorization_error")
        if immediate.status != "authorized":
            return DispatchResult(immediate.status, request.action_id, written.request_id, decision.level,
                                  error_code=immediate.status)
        current_decision = self._policy.decide(request)
        if (not self._same_decision(current_decision, decision)
                or immediate.value.request_fingerprint != decision.request_fingerprint
                or immediate.value.registry_version != decision.registry_version
                or immediate.value.policy_version != decision.policy_version):
            self._confirmations.cancel_authorization(immediate.value)
            return DispatchResult("stale", request.action_id, written.request_id, decision.level,
                                  error_code="authorization_changed")
        return self._run_authorized(request, decision, written.request_id, immediate.value)

    def accept(self, handle: str, current_request: ActionRequest | None = None) -> DispatchResult:
        with self._lock:
            if self._closed:
                return DispatchResult("denied", error_code="dispatcher_closed")
        self._sweep_expired_prompts(exclude_handle=handle)
        if current_request is not None and not isinstance(current_request, ActionRequest):
            return DispatchResult("denied", error_code="invalid_request")
        if not self._dependencies_current():
            return DispatchResult("denied", error_code="dependency_mismatch")
        with self._lock:
            pending = self._pending.get(handle) if isinstance(handle, str) else None
            if pending is None:
                return DispatchResult("denied", error_code="unknown_prompt")
            if not isinstance(pending, _PendingSingle):
                return DispatchResult("denied", error_code="wrong_prompt_type")
            self._pending.pop(handle, None)
        current_request = pending.request if current_request is None else current_request
        try:
            accepted = self._confirmations.accept(pending.token, current_request)
        except Exception:
            return DispatchResult("denied", pending.request.action_id, pending.request_id,
                                  pending.decision.level, error_code="authorization_error")
        if accepted.status != "authorized":
            self._safe_audit("record_confirmation", pending.request_id, pending.request,
                             accepted.status if accepted.status in {"rejected", "expired", "cancelled"} else "cancelled")
            return DispatchResult(accepted.status, pending.request.action_id, pending.request_id,
                                  pending.decision.level, error_code=accepted.status)
        audit = self._safe_audit("record_confirmation", pending.request_id, pending.request, "accepted")
        if not audit.ok:
            self._confirmations.cancel_authorization(accepted.value)
            return DispatchResult("audit_failed", pending.request.action_id, pending.request_id,
                                  pending.decision.level, error_code=audit.code)
        return self._run_authorized(pending.request, pending.decision, pending.request_id, accepted.value)

    def reject(self, handle: str) -> DispatchResult:
        self._sweep_expired_prompts(exclude_handle=handle)
        with self._lock:
            pending = self._pending.pop(handle, None) if isinstance(handle, str) else None
        if pending is None:
            return DispatchResult("denied", error_code="unknown_prompt")
        if isinstance(pending, _PendingPlan):
            outcome = self._confirmations.cancel_plan(pending.token)
            audit_outcome = "rejected" if outcome.status == "cancelled" else outcome.status
            audit_failures = []
            if audit_outcome in {"rejected", "expired", "cancelled"}:
                for request, request_id in zip(pending.plan.requests, pending.request_ids):
                    audit = self._safe_audit("record_confirmation", request_id, request, audit_outcome)
                    if not audit.ok:
                        audit_failures.append(audit.code)
            status = "cancelled" if outcome.status == "cancelled" else outcome.status
            return DispatchResult(status, request_id=pending.request_ids[0],
                                  error_code=audit_failures[0] if audit_failures else None,
                                  audit_failures=tuple(audit_failures))
        outcome = self._confirmations.reject(pending.token)
        audit_outcome = outcome.status if outcome.status in {"expired", "cancelled"} else "rejected"
        audit = self._safe_audit("record_confirmation", pending.request_id, pending.request, audit_outcome)
        return DispatchResult("cancelled" if outcome.status == "rejected" else outcome.status,
                              pending.request.action_id, pending.request_id, pending.decision.level,
                              error_code=None if audit.ok else audit.code)

    def cancel_context(self, context_id: str) -> int:
        self._sweep_expired_prompts()
        with self._lock:
            cancelled = []
            for key, pending in tuple(self._pending.items()):
                pending_context = (pending.request.context_id if isinstance(pending, _PendingSingle)
                                   else pending.plan.requests[0].context_id)
                if pending_context == context_id:
                    self._pending.pop(key, None)
                    cancelled.append(pending)
        count = self._confirmations.cancel_context(context_id)
        for pending in cancelled:
            if isinstance(pending, _PendingSingle):
                self._safe_audit("record_confirmation", pending.request_id, pending.request, "cancelled")
            else:
                for request, request_id in zip(pending.plan.requests, pending.request_ids):
                    self._safe_audit("record_confirmation", request_id, request, "cancelled")
        self._authority.retire_context(context_id)
        return count

    def close_context(self, context_id: str) -> int:
        """Cancel outstanding work and retire a completed interaction context."""
        return self.cancel_context(context_id)

    def shutdown(self) -> tuple[str, ...]:
        """Stop admission and retire dispatcher-owned prompts and running contexts.

        A handler already past the final RUNNING gate is not rolled back. The
        production runtime currently registers no such handlers and does not
        implement asynchronous worker draining.
        """
        with self._lock:
            if self._closed:
                return ()
            self._closed = True
            pending = tuple(self._pending.values())
            self._pending.clear()
            self._pending_reservations = 0
            contexts = set(self._active_context_counts)
            for item in pending:
                if isinstance(item, _PendingSingle):
                    contexts.add(item.request.context_id)
                else:
                    contexts.update(request.context_id for request in item.plan.requests)

        failures = []
        for item in pending:
            try:
                if isinstance(item, _PendingSingle):
                    outcome = self._confirmations.reject(item.token)
                    status = "expired" if outcome.status == "expired" else "cancelled"
                    audit = self._safe_audit("record_confirmation", item.request_id, item.request, status)
                    if not audit.ok:
                        failures.append("confirmation_audit_failed")
                else:
                    outcome = self._confirmations.cancel_plan(item.token)
                    status = "expired" if outcome.status == "expired" else "cancelled"
                    for request, request_id in zip(item.plan.requests, item.request_ids):
                        audit = self._safe_audit("record_confirmation", request_id, request, status)
                        if not audit.ok:
                            failures.append("confirmation_audit_failed")
            except Exception:
                failures.append("confirmation_cleanup_failed")
        for context_id in contexts:
            try:
                self._confirmations.cancel_context(context_id)
                self._authority.retire_context(context_id)
            except Exception:
                failures.append("context_cleanup_failed")
        return tuple(failures)

    def expire_due(self) -> int:
        return self._sweep_expired_prompts()

    def submit_plan(self, plan: ActionPlan) -> DispatchResult:
        with self._lock:
            if self._closed:
                return DispatchResult("denied", error_code="dispatcher_closed")
        self._sweep_expired_prompts()
        if not isinstance(plan, ActionPlan):
            return DispatchResult("denied", error_code="invalid_plan")
        if not self._dependencies_current():
            return DispatchResult("denied", error_code="dependency_mismatch")
        if any(request.parent_action_id is not None or request.parent_request_id is not None
               for request in plan.requests if isinstance(request, ActionRequest)):
            return DispatchResult("denied", error_code="invalid_parent_action")
        try:
            decisions = tuple(self._policy.decide(request) for request in plan.requests)
        except Exception:
            return DispatchResult("denied", error_code="policy_error")
        if not self._dependencies_current():
            return DispatchResult("denied", error_code="dependency_mismatch")
        if any(not self._authority.recognizes(request.source, request.source_name) for request in plan.requests):
            return DispatchResult("denied", error_code="untrusted_source")
        if any(not self._authority.recognizes_context(r.context_id) for r in plan.requests):
            return DispatchResult("denied", error_code="untrusted_context")
        missing = next((r.action_id for r in plan.requests if r.action_id not in self._handler_snapshot), None)
        request_ids = []
        for request, decision in zip(plan.requests, decisions):
            result = self._safe_audit("record_requested", request, decision)
            if not result.ok:
                return DispatchResult("audit_failed", request.action_id, error_code=result.code)
            request_ids.append(result.request_id)
        if any(decision.outcome == "deny" for decision in decisions):
            return DispatchResult("denied", request_id=request_ids[0], error_code="plan_denied")
        if missing:
            return DispatchResult("handler_unavailable", action_id=missing, request_id=request_ids[0],
                                  error_code="handler_unavailable")
        level = max(decision.level for decision in decisions)
        if level is PermissionLevel.RED:
            return DispatchResult("denied", request_id=request_ids[0], permission_level=level,
                                  error_code="plan_denied")
        if level is PermissionLevel.GREEN:
            try:
                authorized = self._confirmations.accept_green_plan(plan.requests, plan.fingerprint)
            except Exception:
                return DispatchResult("denied", request_id=request_ids[0], error_code="authorization_error")
            if authorized.status != "authorized":
                return DispatchResult(authorized.status, request_id=request_ids[0], permission_level=level,
                                      error_code=authorized.status)
            if any(auth.registry_version != decision.registry_version or auth.policy_version != decision.policy_version
                   for auth, decision in zip(authorized.value, decisions)):
                for auth in authorized.value:
                    self._confirmations.cancel_authorization(auth)
                return DispatchResult("stale", request_id=request_ids[0], error_code="plan_changed")
            return self._run_plan_children(plan, decisions, tuple(request_ids), authorized.value)
        try:
            descriptions = [self._registry.get(request.action_id).description(request.params)
                            for request in plan.requests]
        except Exception:
            return DispatchResult("denied", request_id=request_ids[0], permission_level=level,
                                  error_code="plan_description_failed")
        if any(not isinstance(description, str) or not description.strip() for description in descriptions):
            return DispatchResult("denied", request_id=request_ids[0], permission_level=level,
                                  error_code="plan_description_failed")
        text = "Approve these actions in order? " + "; then ".join(descriptions)
        if not self._reserve_pending_prompt():
            audits = self._audit_confirmation_outcome(plan.requests, tuple(request_ids), "cancelled")
            return DispatchResult("capacity_exhausted", request_id=request_ids[0], permission_level=level,
                                  error_code="pending_prompt_capacity",
                                  audit_failures=tuple(item.code for item in audits if not item.ok))
        reserved = True
        requested = None
        try:
            try:
                requested = self._confirmations.request_plan(plan.requests, plan.fingerprint, text)
            except Exception:
                self._audit_confirmation_outcome(plan.requests, tuple(request_ids), "cancelled")
                return DispatchResult("denied", request_id=request_ids[0], error_code="authorization_error")
            if requested.status != "confirmation_required":
                self._audit_confirmation_outcome(plan.requests, tuple(request_ids), "cancelled")
                return DispatchResult(requested.status, request_id=request_ids[0], permission_level=level,
                                      error_code=requested.status)
            try:
                current_decisions = tuple(self._policy.decide(request) for request in plan.requests)
            except Exception:
                self._confirmations.cancel_plan(requested.value.token)
                self._audit_confirmation_outcome(plan.requests, tuple(request_ids), "cancelled")
                return DispatchResult("denied", request_id=request_ids[0], error_code="policy_error")
            if any((old.outcome != new.outcome or old.level != new.level
                    or old.confirmation_text != new.confirmation_text
                    or old.registry_version != new.registry_version or old.policy_version != new.policy_version)
                   for old, new in zip(decisions, current_decisions)):
                self._confirmations.cancel_plan(requested.value.token)
                self._audit_confirmation_outcome(plan.requests, tuple(request_ids), "cancelled")
                return DispatchResult("stale", request_id=request_ids[0], error_code="plan_changed")
            handle = secrets.token_urlsafe(24)
            try:
                self._publish_pending_prompt(handle, _PendingPlan(
                    requested.value.token, plan, decisions, tuple(request_ids), requested.value.expires_at))
            except Exception:
                cleanup_ok = self._cancel_unpublished_plan(requested.value.token)
                audits = self._audit_confirmation_outcome(plan.requests, tuple(request_ids), "cancelled")
                failures = tuple(item.code for item in audits if not item.ok)
                if not cleanup_ok:
                    failures += ("confirmation_cleanup_failed",)
                return DispatchResult("denied", request_id=request_ids[0], permission_level=level,
                                      error_code=("prompt_publication_failed" if cleanup_ok
                                                  else "prompt_publication_cleanup_failed"),
                                      audit_failures=failures)
            reserved = False
            return DispatchResult("confirmation_required", request_id=request_ids[0], permission_level=level,
                                  prompt=DispatchPrompt(handle, requested.value.text, requested.value.expires_at, True))
        finally:
            if reserved:
                self._release_pending_prompt_reservation()

    def accept_plan(self, handle: str, current_plan: ActionPlan | None = None) -> DispatchResult:
        with self._lock:
            if self._closed:
                return DispatchResult("denied", error_code="dispatcher_closed")
        self._sweep_expired_prompts(exclude_handle=handle)
        if current_plan is not None and not isinstance(current_plan, ActionPlan):
            return DispatchResult("denied", error_code="invalid_plan")
        if not self._dependencies_current():
            return DispatchResult("denied", error_code="dependency_mismatch")
        with self._lock:
            pending = self._pending.get(handle) if isinstance(handle, str) else None
            if pending is None:
                return DispatchResult("denied", error_code="unknown_plan_prompt")
            if not isinstance(pending, _PendingPlan):
                return DispatchResult("denied", error_code="wrong_prompt_type")
            self._pending.pop(handle, None)
        current_plan = pending.plan if current_plan is None else current_plan
        try:
            accepted = self._confirmations.accept_plan(pending.token, current_plan.requests, current_plan.fingerprint)
        except Exception:
            return DispatchResult("denied", request_id=pending.request_ids[0], error_code="authorization_error")
        if accepted.status != "authorized":
            for request, request_id in zip(pending.plan.requests, pending.request_ids):
                if accepted.status in {"expired", "cancelled"}:
                    self._safe_audit("record_confirmation", request_id, request, accepted.status)
            return DispatchResult(accepted.status, request_id=pending.request_ids[0], error_code=accepted.status)
        if any(auth.registry_version != decision.registry_version or auth.policy_version != decision.policy_version
               for auth, decision in zip(accepted.value, pending.decisions)):
            for authorization in accepted.value:
                self._confirmations.cancel_authorization(authorization)
            return DispatchResult("stale", request_id=pending.request_ids[0], error_code="plan_changed")
        audits = [self._safe_audit("record_confirmation", rid, req, "accepted")
                  for rid, req in zip(pending.request_ids, pending.plan.requests)]
        if any(not audit.ok for audit in audits):
            for authorization in accepted.value:
                self._confirmations.cancel_authorization(authorization)
            failed = next(audit.code for audit in audits if not audit.ok)
            return DispatchResult("audit_failed", request_id=pending.request_ids[0], error_code=failed)
        return self._run_plan_children(pending.plan, pending.decisions, pending.request_ids, accepted.value)

    def _run_plan_children(self, plan, decisions, request_ids, authorizations):
        results = []
        for request, decision, request_id, authorization in zip(plan.requests, decisions, request_ids, authorizations):
            result = self._run_authorized(request, decision, request_id, authorization)
            results.append(result)
            if result.status != "completed":
                return DispatchResult("partial" if any(item.status == "completed" for item in results) else result.status,
                                      request_id=request_ids[0], permission_level=max(d.level for d in decisions),
                                      error_code=result.error_code, children=tuple(results))
        return DispatchResult("completed", request_id=request_ids[0],
                              permission_level=max(d.level for d in decisions), children=tuple(results))

    def _run_authorized(self, request, decision, request_id, authorization):
        if not self._dependencies_current() or not self._handler_snapshot_current():
            self._confirmations.cancel_authorization(authorization)
            aborted = self._safe_audit("record_execution_aborted", request_id, request, "stale", decision)
            return DispatchResult("stale", request.action_id, request_id, decision.level,
                                  error_code="handler_snapshot_changed",
                                  audit_failures=() if aborted.ok else (aborted.code,))
        handler = self._handler_snapshot.get(request.action_id)
        if handler is None:
            return DispatchResult("handler_unavailable", request.action_id, request_id, decision.level,
                                  error_code="handler_unavailable")
        reservation = self._confirmations.claim_execution(authorization, request)
        if reservation.status != "claimed":
            audit_failures = []
            if decision.outcome == "confirm" and reservation.status in {"cancelled", "expired"}:
                outcome = self._safe_audit("record_confirmation", request_id, request, reservation.status)
                if not outcome.ok:
                    audit_failures.append(outcome.code)
            return DispatchResult(reservation.status, request.action_id, request_id, decision.level,
                                  error_code=reservation.status, audit_failures=tuple(audit_failures))
        ready = self._safe_audit("record_execution_ready", request_id, request, decision)
        if not ready.ok:
            self._confirmations.cancel_authorization(authorization)
            return DispatchResult("audit_failed", request.action_id, request_id, decision.level,
                                  error_code=ready.code)
        if not self._dependencies_current() or not self._handler_snapshot_current():
            self._confirmations.cancel_authorization(authorization)
            aborted = self._safe_audit("record_execution_aborted", request_id, request, "stale", decision)
            return DispatchResult("stale", request.action_id, request_id, decision.level,
                                  error_code="handler_snapshot_changed",
                                  audit_failures=() if aborted.ok else (aborted.code,))
        context_lease = self._authority.lease_context(request.context_id)
        if context_lease is None:
            self._confirmations.cancel_authorization(authorization)
            aborted = self._safe_audit("record_execution_aborted", request_id, request, "stale", decision)
            return DispatchResult("stale", request.action_id, request_id, decision.level,
                                  error_code="context_retired",
                                  audit_failures=() if aborted.ok else (aborted.code,))
        child_submission = ChildSubmissionCapability(
            lambda action_id, params: self._submit_child(request, request_id, action_id, params), context_lease)
        context = ActionContext(request_id, request, child_submission,
                                lambda: self._confirmations.context_cancelled(request.context_id))
        with self._lock:
            if self._closed:
                started = None
            else:
                started = self._confirmations.start_execution(reservation.value, request)
                if started.status == "running":
                    self._active_context_counts[request.context_id] = (
                        self._active_context_counts.get(request.context_id, 0) + 1)
        if started is None:
            self._confirmations.cancel_authorization(authorization)
            aborted = self._safe_audit("record_execution_aborted", request_id, request,
                                       "cancelled", decision)
            return DispatchResult("cancelled", request.action_id, request_id, decision.level,
                                  error_code="dispatcher_closed",
                                  audit_failures=() if aborted.ok else (aborted.code,))
        if started.status != "running":
            audit_failures = []
            if started.status in {"cancelled", "expired", "stale"}:
                aborted = self._safe_audit("record_execution_aborted", request_id, request,
                                           started.status, decision)
                if not aborted.ok:
                    audit_failures.append(aborted.code)
            return DispatchResult(started.status, request.action_id, request_id, decision.level,
                                  error_code=started.status, audit_failures=tuple(audit_failures))
        audit_failures = []
        started_at = time.perf_counter()
        handler_entry_timestamp = time.time()
        handler_error = None
        fatal_error = None
        fatal_traceback = None
        try:
            value = handler(request, context)
        except Exception as exc:
            handler_error = exc
        except BaseException as exc:
            handler_error = exc
            fatal_error = exc
            fatal_traceback = exc.__traceback__
        finally:
            # Begin the fixed grace period at handler exit, including non-Exception
            # BaseException exits that intentionally propagate to the application.
            child_submission._expire_after(CHILD_CAPABILITY_GRACE_SECONDS)
            with self._lock:
                active = self._active_context_counts.get(request.context_id, 0)
                if active <= 1:
                    self._active_context_counts.pop(request.context_id, None)
                else:
                    self._active_context_counts[request.context_id] = active - 1
        if handler_error is not None:
            self._confirmations.finish_execution(reservation.value, failed=True)
            duration_ms = min(7 * 86400 * 1000, max(0, int((time.perf_counter() - started_at) * 1000)))
            start_audit = self._safe_audit("record_execution_started", request_id, request, decision,
                                           handler_entry_timestamp)
            if not start_audit.ok:
                audit_failures.append(start_audit.code)
            error = self._safe_audit("record_execution_finished", request_id, request, "failed", duration_ms,
                                     handler_error)
            if not error.ok:
                audit_failures.append(error.code)
            if fatal_error is not None:
                raise fatal_error.with_traceback(fatal_traceback)
            return DispatchResult("failed", request.action_id, request_id, decision.level,
                                  error_code="handler_failed", audit_failures=tuple(audit_failures))
        self._confirmations.finish_execution(reservation.value)
        duration_ms = min(7 * 86400 * 1000, max(0, int((time.perf_counter() - started_at) * 1000)))
        started_audit = self._safe_audit("record_execution_started", request_id, request, decision,
                                         handler_entry_timestamp)
        if not started_audit.ok:
            audit_failures.append(started_audit.code)
        completed = self._safe_audit("record_execution_finished", request_id, request, "completed", duration_ms)
        if not completed.ok:
            audit_failures.append(completed.code)
        return DispatchResult("completed", request.action_id, request_id, decision.level,
                              value=value, audit_failures=tuple(audit_failures))

    def _safe_audit(self, method, *args):
        try:
            result = getattr(self._logger, method)(*args)
            return result if isinstance(result, AuditWriteResult) else AuditWriteResult(False, "logger_error")
        except Exception:
            return AuditWriteResult(False, "logger_error")

    def _reserve_pending_prompt(self):
        """Reserve capacity atomically before creating a manager prompt record."""
        with self._lock:
            if self._closed:
                return False
            if len(self._pending) + self._pending_reservations >= self._max_pending_prompts:
                return False
            self._pending_reservations += 1
            return True

    def _publish_pending_prompt(self, handle, pending):
        """Atomically transfer one reservation into the visible pending map."""
        with self._lock:
            if self._closed:
                raise RuntimeError("dispatcher is closed")
            if self._pending_reservations < 1 or handle in self._pending:
                raise RuntimeError("pending prompt reservation invariant failed")
            self._pending[handle] = pending
            # Insert first: if mapping growth fails, the caller's finally block
            # still owns and releases its reservation.
            self._pending_reservations -= 1

    def _release_pending_prompt_reservation(self):
        with self._lock:
            if self._pending_reservations:
                self._pending_reservations -= 1

    def _cancel_unpublished_single_prompt(self, token):
        """Retire a manager token whose UI handle could not be published."""
        try:
            result = self._confirmations.reject(token)
        except Exception:
            return False
        return result.status in {"rejected", "expired", "cancelled", "unknown"}

    def _cancel_unpublished_plan(self, token):
        """Retire a manager plan whose UI handle could not be published."""
        try:
            result = self._confirmations.cancel_plan(token)
        except Exception:
            return False
        return result.status in {"cancelled", "expired", "unknown"}

    def _audit_confirmation_outcome(self, requests, request_ids, outcome):
        return tuple(self._safe_audit("record_confirmation", request_id, request, outcome)
                     for request, request_id in zip(requests, request_ids))

    def _handler_snapshot_current(self):
        return (self._handlers.frozen and self._handlers.version == self._handler_version
                and self._handlers._dispatcher_bound)

    def _dependencies_current(self):
        """Fail closed if composition-time identity wiring has changed."""
        return (self._policy.registry is self._registry
                and self._policy.authority is self._authority
                and self._confirmations.policy is self._policy)

    def _sweep_expired_prompts(self, exclude_handle=None):
        """Demand-driven cleanup; clock checks and audit writes stay outside dispatcher locks."""
        try:
            self._confirmations.expire_due()
        except Exception:
            # Every acceptance and execution claim independently validates expiry.
            pass
        with self._lock:
            candidates = tuple((handle, pending) for handle, pending in self._pending.items()
                               if handle != exclude_handle)
        expired = []
        for handle, pending in candidates:
            try:
                due = self._confirmations.is_expired(pending.expires_at)
            except Exception:
                due = False
            if not due:
                continue
            with self._lock:
                if self._pending.get(handle) is pending:
                    self._pending.pop(handle, None)
                    expired.append(pending)
        for pending in expired:
            if isinstance(pending, _PendingSingle):
                self._safe_audit("record_confirmation", pending.request_id, pending.request, "expired")
            else:
                for request, request_id in zip(pending.plan.requests, pending.request_ids):
                    self._safe_audit("record_confirmation", request_id, request, "expired")
        return len(expired)

    @staticmethod
    def _same_decision(first, expected):
        return (isinstance(first, PermissionDecision) and first.action_id == expected.action_id
                and first.level == expected.level and first.outcome == expected.outcome
                and first.request_fingerprint == expected.request_fingerprint
                and first.registry_version == expected.registry_version
                and first.policy_version == expected.policy_version
                and first.confirmation_text == expected.confirmation_text)
