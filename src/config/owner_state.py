"""Owner-state locations, carried by Settings (P11X-05, closed 2026-12-14).

The owner's governed configuration, evolution ledger, credential store,
service and site registries, action log, sessions and evolution staging used
to live only as module-level defaults (``DEFAULT_CONFIG_PATH`` and its
siblings), several of them copied into other modules at import. Settings could
not move them; a test harness isolated them by patching up to nine modules;
the Phase 11 closure (ledger P11Z-11, P11X-05) recorded the gap.

``Settings`` now carries each one. This module is the single place that maps
a Settings field to every module attribute holding that location, and binds
them:

    bind_owner_state(settings)   called by the composition root
                                 (``src/composition.build_runtime``) - every
                                 entry point builds through it

A field whose value is the built-in default binds nothing, so an installation
that never set one behaves byte-for-byte as before and finds its data where it
always was - and a test that patched a module attribute keeps its patch. A
field set to anything else (``MANAGER_ACCOUNTS_PATH=...``, or a harness's own
Settings) becomes the location every one of those modules uses. The owning
modules read their location when called, never at import, so a bound value is
seen everywhere. ``snapshot()``/``restore()`` exist for tests.
"""

from __future__ import annotations

import importlib
import sys
from dataclasses import fields
from pathlib import Path
from typing import Any

# Settings field -> every (module, attribute) that holds that location.
OWNER_STATE_BINDINGS: "dict[str, tuple[tuple[str, str], ...]]" = {
    "governed_config_path": (
        ("src.services.evolution.governed_config", "DEFAULT_CONFIG_PATH"),
        ("src.services.evolution.ecosystem_evolution", "DEFAULT_CONFIG_PATH"),
        ("src.services.evolution.inventory", "DEFAULT_CONFIG_PATH"),
        ("scripts.control_center", "DEFAULT_CONFIG_PATH"),
        ("scripts.export_ui", "DEFAULT_CONFIG_PATH"),
        ("scripts.heartbeat", "DEFAULT_CONFIG_PATH"),
        ("scripts.serve_ui", "DEFAULT_CONFIG_PATH"),
    ),
    "evolution_ledger_path": (
        ("src.services.evolution.ledger_store", "DEFAULT_LEDGER_PATH"),
        ("src.services.evolution.ecosystem_evolution", "DEFAULT_LEDGER_PATH"),
        ("scripts.control_center", "DEFAULT_LEDGER_PATH"),
    ),
    "accounts_path": (
        ("src.services.credentials.account_store_file", "DEFAULT_ACCOUNTS_PATH"),
        ("src.services.evolution.ecosystem_evolution", "DEFAULT_ACCOUNTS_PATH"),
        ("src.services.evolution.inventory", "DEFAULT_ACCOUNTS_PATH"),
        ("scripts.control_center", "DEFAULT_ACCOUNTS_PATH"),
        ("scripts.export_ui", "DEFAULT_ACCOUNTS_PATH"),
        ("scripts.heartbeat", "DEFAULT_ACCOUNTS_PATH"),
        ("scripts.ecosystem_cli", "DEFAULT_ACCOUNTS_PATH"),
    ),
    "services_path": (
        ("src.services.connections.service_registry", "DEFAULT_SERVICES_PATH"),
        ("scripts.control_center", "DEFAULT_SERVICES_PATH"),
    ),
    "sites_path": (
        ("src.services.connections.site_registry", "DEFAULT_SITES_PATH"),
        ("scripts.control_center", "DEFAULT_SITES_PATH"),
    ),
    "action_log_path": (
        ("src.services.audit.action_log", "DEFAULT_ACTION_LOG_PATH"),
        ("scripts.control_center", "DEFAULT_ACTION_LOG_PATH"),
        ("scripts.serve_ui", "DEFAULT_ACTION_LOG_PATH"),
    ),
    "sessions_dir": (
        ("src.services.sessions.store", "DEFAULT_SESSIONS_DIR"),
    ),
    "evolution_staging_dir": (
        ("src.services.evolution.ecosystem_evolution", "DEFAULT_STAGING_DIR"),
        ("scripts.control_center", "DEFAULT_STAGING_DIR"),
    ),
    "evolution_backups_dir": (
        ("src.services.evolution.ecosystem_evolution", "DEFAULT_BACKUPS_DIR"),
        ("scripts.control_center", "DEFAULT_BACKUPS_DIR"),
    ),
    "tls_dir": (
        ("scripts.dev_tls", "DEFAULT_TLS_DIR"),
    ),
}

# Modules an entry point may not have loaded; binding never imports a script.
_IMPORT_IF_ABSENT = ("src.",)


def _defaults() -> "dict[str, str]":
    from src.config.settings import Settings

    return {f.name: f.default for f in fields(Settings) if f.name in OWNER_STATE_BINDINGS}


_REPO_ROOT = Path(__file__).resolve().parents[2]


def _running_as(module_name: str) -> "Any | None":
    """The ``__main__`` module when the program was started as that module's
    file (``python scripts/serve_ui.py``): its globals live in ``__main__``,
    not under its own name, so binding only ``scripts.serve_ui`` would miss
    the copy the running server actually reads (found at runtime, 2026-12-14:
    the served page's action log stayed in data/)."""
    main = sys.modules.get("__main__")
    started = getattr(main, "__file__", None)
    if not started:
        return None
    expected = _REPO_ROOT.joinpath(*module_name.split(".")).with_suffix(".py")
    try:
        return main if Path(started).resolve() == expected.resolve() else None
    except OSError:  # pragma: no cover
        return None


def _modules(field_name: str):
    for module_name, attribute in OWNER_STATE_BINDINGS[field_name]:
        module = sys.modules.get(module_name)
        if module is None and module_name.startswith(_IMPORT_IF_ABSENT):
            try:
                module = importlib.import_module(module_name)
            except ImportError:  # pragma: no cover - an optional module
                module = None
        if module is not None and hasattr(module, attribute):
            yield module, attribute
        running = _running_as(module_name)
        if running is not None and running is not module and hasattr(running, attribute):
            yield running, attribute


def bind_owner_state(settings: Any) -> "dict[str, Path]":
    """Point every holder of an owner-state location at ``settings``' value,
    for each field that is not the built-in default. Returns what was bound."""
    defaults = _defaults()
    bound: "dict[str, Path]" = {}
    for field_name in OWNER_STATE_BINDINGS:
        value = str(getattr(settings, field_name, defaults.get(field_name)) or "").strip()
        if not value or value == defaults.get(field_name):
            continue
        location = Path(value)
        for module, attribute in _modules(field_name):
            setattr(module, attribute, location)
        bound[field_name] = location
    return bound


def owner_state_locations(settings: Any) -> "dict[str, Path]":
    """Every owner-state location ``settings`` names - for a status view."""
    defaults = _defaults()
    return {name: Path(str(getattr(settings, name, defaults[name]) or defaults[name])) for name in OWNER_STATE_BINDINGS}


def snapshot() -> "dict[tuple[str, str], Any]":
    """Every bound attribute's current value - for a test to restore."""
    taken = {}
    for field_name in OWNER_STATE_BINDINGS:
        for module, attribute in _modules(field_name):
            taken[(module.__name__, attribute)] = getattr(module, attribute)
    return taken


def restore(taken: "dict[tuple[str, str], Any]") -> None:
    """Put every holder back as ``taken`` had it - and a holder first loaded
    since (a script imported during a test) back to the built-in default."""
    defaults = _defaults()
    for field_name in OWNER_STATE_BINDINGS:
        for module, attribute in _modules(field_name):
            key = (module.__name__, attribute)
            setattr(module, attribute, taken[key] if key in taken else Path(defaults[field_name]))
