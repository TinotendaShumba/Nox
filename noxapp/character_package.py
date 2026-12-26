"""Non-executing validator for external character package directories and ZIP archives."""

from __future__ import annotations

import importlib.util
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Mapping

from .character_api import CHARACTER_API_VERSION


MANIFEST_NAME = "character.json"
SUPPORTED_ASSET_SUFFIXES = frozenset({".svg", ".png", ".webp", ".gif"})
FORBIDDEN_MANIFEST_KEYS = frozenset({"install", "installer", "scripts", "post_install", "pre_install", "commands"})
FORBIDDEN_EXECUTABLE_SUFFIXES = frozenset({".exe", ".com", ".bat", ".cmd", ".ps1", ".sh", ".msi", ".dll", ".so", ".dylib"})
MAX_FILES = 512
MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
MAX_API_VERSION_COMPONENT_DIGITS = 6
_API_VERSION = re.compile(r"([0-9]{1,%d})\.([0-9]{1,%d})" %
                          (MAX_API_VERSION_COMPONENT_DIGITS, MAX_API_VERSION_COMPONENT_DIGITS))


@dataclass(frozen=True)
class PackageIssue:
    code: str
    message: str
    path: str | None = None


@dataclass(frozen=True)
class PackageValidationReport:
    valid: bool
    # Legacy field: means same-major preflight compatibility only, not feature support.
    compatible: bool
    source: str
    manifest: Mapping[str, object] | None = None
    issues: tuple[PackageIssue, ...] = field(default_factory=tuple)
    host_api_version: str = CHARACTER_API_VERSION
    minor_compatible: bool = False
    api_version_relation: str = "unknown"
    runtime_features_verified: bool = False


def _safe_relative(value):
    if not isinstance(value, str) or not value or "\x00" in value:
        return False
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized)
    return not path.is_absolute() and all(part not in ("", ".", "..") for part in path.parts) and ":" not in path.parts[0]


def _version(value):
    return isinstance(value, str) and re.fullmatch(r"\d+\.\d+", value) is not None


def _parse_api_version(value):
    """Parse bounded ASCII major.minor metadata without converting unbounded input."""
    if not isinstance(value, str):
        return None
    match = _API_VERSION.fullmatch(value)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def _dependencies(value):
    if not isinstance(value, list):
        return False
    return all(isinstance(item, dict) and set(item) == {"distribution", "import"}
               and isinstance(item["distribution"], str) and bool(item["distribution"].strip())
               and isinstance(item["import"], str) and bool(item["import"].strip())
               for item in value)


def _manifest_issues(manifest, files, source, check_dependencies):
    issues = []
    if not isinstance(manifest, dict):
        return [PackageIssue("manifest_type", "manifest root must be a JSON object", MANIFEST_NAME)]
    forbidden = sorted(FORBIDDEN_MANIFEST_KEYS.intersection(manifest))
    if forbidden:
        issues.append(PackageIssue("install_steps", "installation/execution fields are forbidden: " + ", ".join(forbidden), MANIFEST_NAME))
    required = {"name", "version", "api_version", "entry_point", "assets", "dependencies"}
    for key in sorted(required - set(manifest)):
        issues.append(PackageIssue("missing_field", "missing required field: " + key, MANIFEST_NAME))
    if not isinstance(manifest.get("name"), str) or not manifest.get("name", "").strip():
        issues.append(PackageIssue("invalid_name", "name must be a non-empty string", MANIFEST_NAME))
    if not _version(manifest.get("version")):
        issues.append(PackageIssue("invalid_version", "version must use major.minor form", MANIFEST_NAME))
    api = manifest.get("api_version")
    api_version = _parse_api_version(api)
    host_version = _parse_api_version(CHARACTER_API_VERSION)
    if api_version is None:
        issues.append(PackageIssue("api_version_invalid",
                                   "api_version must use ASCII major.minor components of at most %d digits" %
                                   MAX_API_VERSION_COMPONENT_DIGITS, MANIFEST_NAME))
    elif host_version is None or api_version[0] != host_version[0]:
        issues.append(PackageIssue("api_incompatible", "package API %r is incompatible with supported API %s" %
                                   (api, CHARACTER_API_VERSION), MANIFEST_NAME))
    entry = manifest.get("entry_point")
    if not isinstance(entry, dict) or set(entry) != {"module", "factory"}:
        issues.append(PackageIssue("invalid_entry_point", "entry_point must contain module and factory", MANIFEST_NAME))
    else:
        module = entry["module"]
        factory = entry["factory"]
        if not _safe_relative(module) or not module.endswith(".py") or not isinstance(factory, str) or not re.fullmatch(r"[A-Za-z_]\w*", factory):
            issues.append(PackageIssue("invalid_entry_point", "entry point must be a safe Python file and factory identifier", MANIFEST_NAME))
        elif module not in files:
            issues.append(PackageIssue("missing_entry_point", "entry-point file is missing", module))
    assets = manifest.get("assets")
    if not isinstance(assets, list) or any(not isinstance(path, str) for path in assets):
        issues.append(PackageIssue("invalid_assets", "assets must be a list of relative paths", MANIFEST_NAME))
    else:
        for asset in assets:
            if not _safe_relative(asset):
                issues.append(PackageIssue("unsafe_asset_path", "asset path must stay within the package", str(asset)))
            elif Path(asset).suffix.lower() not in SUPPORTED_ASSET_SUFFIXES:
                issues.append(PackageIssue("unsupported_asset", "unsupported asset format", asset))
            elif asset not in files:
                issues.append(PackageIssue("missing_asset", "referenced asset is missing", asset))
    deps = manifest.get("dependencies")
    if not _dependencies(deps):
        issues.append(PackageIssue("invalid_dependencies", "dependencies must be [{distribution, import}] entries", MANIFEST_NAME))
    elif check_dependencies:
        for dependency in deps:
            try:
                present = importlib.util.find_spec(dependency["import"]) is not None
            except (ImportError, ValueError, ModuleNotFoundError):
                present = False
            if not present:
                issues.append(PackageIssue("missing_dependency", "required import is not available: %s (%s)" %
                                           (dependency["import"], dependency["distribution"])))
    known = required | {"description", "author", "license"}
    for key in sorted(set(manifest) - known):
        issues.append(PackageIssue("unknown_field", "unsupported manifest field: " + key, MANIFEST_NAME))
    return issues


def validate_package(source, check_dependencies=True):
    """Preflight a package without importing it.

    ``compatible`` retains its historical same-major meaning. ``minor_compatible``
    means the package's minor version is no newer than this host's. Neither field
    verifies runtime feature availability; that requires an adapter/capability check.
    """
    source = Path(source)
    issues = []
    manifest = None
    files = set()
    if source.is_dir():
        root = source.resolve()
        entries = list(source.rglob("*"))
        files = {p.relative_to(source).as_posix() for p in entries if p.is_file()}
        if len(files) > MAX_FILES:
            issues.append(PackageIssue("package_too_large", "package has too many files"))
        for path in entries:
            if path.is_symlink():
                issues.append(PackageIssue("symlink_rejected", "symbolic links are not allowed", path.relative_to(source).as_posix()))
            elif path.is_file() and root not in path.resolve().parents:
                issues.append(PackageIssue("path_escape", "file resolves outside the package", str(path)))
            elif path.is_file() and path.suffix.lower() in FORBIDDEN_EXECUTABLE_SUFFIXES:
                issues.append(PackageIssue("executable_rejected", "executable/binary payloads are not allowed",
                                           path.relative_to(source).as_posix()))
        manifest_path = source / MANIFEST_NAME
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                issues.append(PackageIssue("manifest_parse", "cannot read JSON manifest: %s" % exc, MANIFEST_NAME))
    elif source.is_file() and source.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(source) as archive:
                infos = archive.infolist()
                if len(infos) > MAX_FILES:
                    issues.append(PackageIssue("package_too_large", "archive has too many entries"))
                if sum(info.file_size for info in infos) > MAX_UNCOMPRESSED_BYTES:
                    issues.append(PackageIssue("package_too_large", "archive exceeds uncompressed size limit"))
                for info in infos:
                    name = info.filename
                    if not _safe_relative(name.rstrip("/")):
                        issues.append(PackageIssue("unsafe_archive_path", "archive contains an unsafe path", name))
                        continue
                    if info.is_dir():
                        continue
                    if name in files:
                        issues.append(PackageIssue("duplicate_archive_path", "archive has duplicate paths", name))
                    files.add(name)
                    suffix = Path(name).suffix.lower()
                    if suffix in FORBIDDEN_EXECUTABLE_SUFFIXES:
                        issues.append(PackageIssue("executable_rejected", "executable/binary payloads are not allowed", name))
                    # ZIP Unix mode: reject symlinks rather than interpreting their targets.
                    if (info.external_attr >> 16) & 0o170000 == 0o120000:
                        issues.append(PackageIssue("symlink_rejected", "archive symlinks are not allowed", name))
                manifest_names = [name for name in files if PurePosixPath(name).name == MANIFEST_NAME]
                if manifest_names != [MANIFEST_NAME]:
                    issues.append(PackageIssue("manifest_location", "archive must contain one root character.json manifest"))
                elif MANIFEST_NAME in files:
                    try:
                        manifest = json.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
                    except (UnicodeError, json.JSONDecodeError, KeyError) as exc:
                        issues.append(PackageIssue("manifest_parse", "cannot read JSON manifest: %s" % exc, MANIFEST_NAME))
        except (OSError, zipfile.BadZipFile) as exc:
            issues.append(PackageIssue("archive_read", "cannot read ZIP archive: %s" % exc))
    else:
        issues.append(PackageIssue("source_type", "source must be a package directory or .zip file"))
    if manifest is None and not any(issue.code == "manifest_parse" for issue in issues):
        issues.append(PackageIssue("manifest_missing", "root character.json manifest is required", MANIFEST_NAME))
    compatible = False
    minor_compatible = False
    api_version_relation = "unknown"
    if manifest is not None:
        extra = _manifest_issues(manifest, files, str(source), check_dependencies)
        issues.extend(extra)
        api = manifest.get("api_version") if isinstance(manifest, dict) else None
        parsed_api = _parse_api_version(api)
        parsed_host = _parse_api_version(CHARACTER_API_VERSION)
        if parsed_api is not None and parsed_host is not None:
            package_major, package_minor = parsed_api
            host_major, host_minor = parsed_host
            compatible = package_major == host_major
            minor_compatible = compatible and package_minor <= host_minor
            if not compatible:
                api_version_relation = "incompatible_major"
            elif package_minor == host_minor:
                api_version_relation = "exact"
            elif package_minor < host_minor:
                api_version_relation = "older_minor"
            else:
                api_version_relation = "newer_minor"
        else:
            api_version_relation = "invalid"
    valid = manifest is not None and not issues
    return PackageValidationReport(valid=valid, compatible=bool(compatible), source=str(source),
                                   manifest=manifest if isinstance(manifest, dict) else None, issues=tuple(issues),
                                   host_api_version=CHARACTER_API_VERSION,
                                   minor_compatible=bool(minor_compatible),
                                   api_version_relation=api_version_relation,
                                   runtime_features_verified=False)
