# Permission runtime bootstrap (Stage 5.1)

## Status

The application composition root now constructs and owns one `PermissionRuntime` before constructing `Nox`. The runtime contains the authority, registry, policy, confirmation manager, logger, frozen handler registry and dispatcher. The handler registry is intentionally empty in Stage 5.1. Submissions without a registered handler return `handler_unavailable`; no production effect can run through the bootstrap dispatcher.

**Production action migration has not started.** Existing `Reply.action`, PC, routine, chain, plugin, file, system, process, media and UI execution routes remain direct. The runtime status explicitly reports that action migration is incomplete and legacy actions are not centrally mediated. Passing bootstrap tests does not make Nox a system-wide permission boundary.

## Construction and startup

`main()` resolves a stable per-user path (`%LOCALAPPDATA%\Nox\permission-audit.jsonl` on Windows), acquires its sibling `.lock` file, builds the permission dependency graph, freezes an empty handler registry, constructs the dispatcher, and only then constructs `Nox(permission_runtime=...)`.

The logger, policy, confirmation manager and dispatcher use the same registry and authority instances. The logger validates existing history during startup. Any lock, audit-history, dependency or runtime-construction failure aborts startup before `Nox` construction and before the Qt event loop. There is no permission-runtime fallback.

## Audit ownership

`AuditPathOwnership` locks byte zero of the sibling lock file using non-blocking `msvcrt.locking(..., LK_NBLCK, 1)` on Windows. It ensures that the byte exists, seeks to offset zero before locking, and retains the open handle for the runtime lifetime. The file is not deleted on release. Its existence or old contents do not indicate an active owner; OS lock state does. Process termination releases the OS lock. A standard-library `fcntl.flock` implementation is used on POSIX.

Paths are resolved before deriving the lock path. This is a single-process-owner rule for the same canonical path, not protection against aliases, hostile file replacement, compromised user permissions or cryptographic tampering. The JSONL log is not cryptographically tamper-evident.

## Shutdown

`QApplication.aboutToQuit` closes the runtime. The path is idempotent and also called from a `finally` block in `main()`; a one-shot wrapper prevents duplicate cleanup calls. Dispatcher shutdown rejects new submissions, cancels pending prompt records and retires contexts it currently knows about. The logger then closes admission to further writes, and audit ownership is released last. Cleanup failures are returned as controlled failure codes and printed to stderr; failure to close the logger does not skip lock release.

The dispatcher can cancel pending confirmations and tracked synchronous contexts. Stage 5.1 has no production handlers and does not implement asynchronous worker draining, cooperative worker cancellation, or a task registry. A handler already past the RUNNING gate cannot be rolled back. Those guarantees must be designed and tested before asynchronous production actions are migrated.

## Plugin behavior

Plugins are disabled on the production `Nox` instance. Startup does not create the plugin directory or import plugin modules. Matching returns no plugin, invocation returns false, and reload/list commands report the disabled state. Existing plugin tests may still use `PluginMixin` in an explicitly enabled test host; that does not enable plugins in production. No replacement plugin API or sandbox is introduced.

The runtime is an application composition boundary, not a sandbox against hostile Python introspection or code executing in the same process.
