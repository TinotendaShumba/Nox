"""Permission primitives for the incremental Nox action authorization migration."""

from .models import ActionRequest, PermissionDecision, PermissionLevel, SourceAuthority, TrustedSource
from .policy import PermissionPolicy
from .registry import ActionDefinition, ActionRegistry, build_default_registry
from .confirmation import (AuthorizationResult, ConfirmationManager, ConfirmationPrompt, ConfirmationResult,
                           ConfirmationToken, ExecutionClaim, PlanConfirmationPrompt, PlanConfirmationToken)
from .logging import ActionAuditEvent, ActionLogger, AuditWriteResult
from .dispatcher import ActionContext, ActionDispatcher, ActionHandlerRegistry, ActionPlan, DispatchPrompt, DispatchResult
from .runtime import (AuditOwnershipError, AuditPathOwnership, PermissionRuntime,
                      PermissionRuntimeStatus, RuntimeCloseResult, default_audit_path)

__all__ = [
    "ActionDefinition", "ActionRegistry", "ActionRequest", "PermissionDecision", "PermissionLevel",
    "PermissionPolicy", "SourceAuthority", "TrustedSource", "build_default_registry",
    "ConfirmationManager", "ConfirmationPrompt", "ConfirmationResult", "ConfirmationToken",
    "AuthorizationResult", "ExecutionClaim",
    "ActionAuditEvent", "ActionLogger", "AuditWriteResult",
    "ActionContext", "ActionDispatcher", "ActionHandlerRegistry", "ActionPlan", "DispatchPrompt", "DispatchResult",
    "PlanConfirmationPrompt", "PlanConfirmationToken",
    "AuditOwnershipError", "AuditPathOwnership", "PermissionRuntime",
    "PermissionRuntimeStatus", "RuntimeCloseResult", "default_audit_path",
]
