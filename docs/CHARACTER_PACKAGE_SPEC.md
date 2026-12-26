# Nox Character Package Specification

## Required layout

```text
character-package.zip
├── character.json
├── character.py
└── assets/
    ├── idle.svg
    └── expressions.png
```

The root manifest is required. The entry-point module and every referenced asset must be inside the package. Paths use relative `/` separators; absolute paths, drive prefixes, `..`, symlinks, duplicate ZIP paths, and paths escaping the package are rejected.

## Manifest

```json
{
  "name": "example-character",
  "version": "1.0",
"api_version": "1.1",
  "entry_point": {
    "module": "character.py",
    "factory": "create_character"
  },
  "assets": ["assets/idle.svg", "assets/expressions.png"],
  "dependencies": [],
  "description": "Example presentation package",
  "author": "Character developer",
  "license": "CC0-1.0"
}
```

Required fields: `name`, `version`, `api_version`, `entry_point`, `assets`, `dependencies`. `version` and `api_version` use `major.minor` strings. For `api_version`, both components must contain 1–6 ASCII decimal digits; longer or malformed values produce the controlled `api_version_invalid` validation issue. The bound prevents oversized metadata from reaching integer conversion. `entry_point` has exactly `module` and `factory`; the factory is a Python identifier. Dependencies are objects with exactly `distribution` and `import` strings. Example: `{"distribution":"Pillow","import":"PIL"}`. The validator checks import availability only; it never installs dependencies.

Allowed optional metadata fields: `description`, `author`, `license`. Installation fields (`install`, `installer`, `scripts`, `pre_install`, `post_install`, `commands`) and unknown fields are rejected. Python source files are not executed during validation.

## Assets and animation names

Supported declared asset types: SVG, PNG, WebP, and GIF. Every declared path must exist and use one of those suffixes. Packages must not include executable or native binary payloads (`.exe`, `.com`, `.bat`, `.cmd`, `.ps1`, `.sh`, `.msi`, `.dll`, `.so`, `.dylib`). SVG content and decompression/resource limits still require runtime review before activation.

Animation/state names are lowercase ASCII (`idle`, `thinking`, `wave`); namespaced forms may use dots (`celebration.burst`). Document each name, whether it loops by default, whether it is one-shot, and its normal priority. Missing optional names must return `False` rather than raising.

## Entry point and lifecycle

After a future explicit approval and import stage, Nox may import `module` and call `factory()`. It must return a `Character` from `noxapp.character_api`. Validation alone never imports it. The host then calls `attach(host, viewport_size)`, `set_state` / `play` / `set_expression`, `tick`, `paint`, and finally idempotent `shutdown`.

## Resource, performance, and compatibility requirements

- No automatic installation, subprocess launch, network activity, or access to privileged Nox services.
- No blocking work, disk I/O, inference, or unbounded allocation in `tick()` or `paint()`.
- Bounded assets/caches and prompt cleanup of timers, callbacks, Qt resources, and file handles.
- API major must match the host-supported major. Unknown major means reject; do not attempt best-effort import. Minor versions are backward-compatible additions: an older package minor may run on a newer host, but a newer package minor is not thereby supported by an older host.
- `validate_package()` is non-executing preflight. Its legacy `compatible` field means same-major compatibility. `minor_compatible` reports whether the package minor is no newer than the host minor. `runtime_features_verified` is always false: only a host adapter can inspect a loaded character's capabilities. A same-major newer-minor package may be structurally valid while not activation-compatible with the current host. Future activation requires a valid static report, `minor_compatible=True`, and runtime verification of every optional API feature the host intends to call. `compatible=True` alone never approves activation.
- The manifest `api_version` is the authoritative package declaration. A concrete character should declare its version explicitly for diagnostics, but a class attribute inherited from the base `Character` class is not evidence that the implementation provides API 1.1 features. Runtime capability checks remain required.
- A package failure must leave the previous character available. Import/switch/rollback are not implemented by this validator.
- Packages should include a standalone mock-host test harness and run without Nox intelligence, Ollama, microphone, or desktop automation.

## Incoming ZIP workflow (future)

Place candidate archives under `incoming/claude/`. The future review tool should dry-run validation, report compatibility/dependency/asset issues, reject executable installation steps, and require explicit approval before any activation. It must not execute Python during ZIP validation. It should stage into a versioned package directory, retain the current selection, atomically switch only after runtime validation, and support rollback. This specification currently provides validation only; no importer or installer is enabled.
