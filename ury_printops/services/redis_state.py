"""Redis-backed transient state for the URY printer subsystem.

All keys are stored through ``frappe.cache()`` (``RedisWrapper``). Values that
pass through ``set_value`` / ``get_value`` are pickled automatically by Frappe.
Raw list operations (``lpush``, ``lrange``, ``ltrim``) are not pickled, so this
module handles pickling explicitly for the health-history list.
"""

from __future__ import annotations

import pickle
from typing import Any

import frappe

PREFIX_HEALTH = "ury_printops:health"
PREFIX_HEALTH_HISTORY = "ury_printops:health_history"
PREFIX_HEALTH_META = "ury_printops:health:meta"

# Health state is useful for a few days of diagnostics, then it can expire.
HEALTH_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days

# Bounded history to avoid unbounded Redis growth.
HEALTH_HISTORY_MAX_ITEMS = 100


def _health_key(printer_key: str) -> str:
    return f"{PREFIX_HEALTH}:{printer_key}"


def _health_history_key(printer_key: str) -> str:
    return f"{PREFIX_HEALTH_HISTORY}:{printer_key}"


# ---------------------------------------------------------------------------
# Printer health state and history
# ---------------------------------------------------------------------------

def save_health_state(printer_key: str, data: dict[str, Any]) -> None:
    """Persist the current health snapshot for a printer."""
    cache = frappe.cache()
    key = _health_key(printer_key)
    cache.delete_value(key)
    cache.set_value(key, data, expires_in_sec=HEALTH_TTL_SECONDS)


def get_health_state(printer_key: str) -> Any:
    """Return the current health snapshot or ``None``."""
    return frappe.cache().get_value(_health_key(printer_key))


def get_all_health_states() -> dict[str, Any]:
    """Return all current printer health snapshots indexed by ``printer_key``.

    Strips the site prefix from Redis keys, parses the printer key, and reads
    each snapshot through ``get_value``.
    """
    cache = frappe.cache()
    keys = cache.get_keys(f"{PREFIX_HEALTH}:*")
    states: dict[str, Any] = {}

    prefix_with_sep = f"{PREFIX_HEALTH}:"

    for raw_key in keys:
        try:
            key = raw_key.decode("utf-8") if isinstance(raw_key, bytes) else raw_key
            _prefix, bare_key = key.split("|", 1)
            # The scheduler metadata key shares the health prefix.
            if bare_key == PREFIX_HEALTH_META:
                continue
            if not bare_key.startswith(prefix_with_sep):
                continue
            printer_key = bare_key[len(prefix_with_sep) :]
            data = cache.get_value(bare_key)
            if data is not None:
                states[printer_key] = data
        except Exception:
            continue

    return states


def delete_health_state(printer_key: str) -> None:
    """Remove the current health snapshot for a printer."""
    frappe.cache().delete_value(_health_key(printer_key))


def add_health_history(printer_key: str, status: Any) -> None:
    """Push a status entry to the front of the printer's bounded history.

    The list is trimmed to ``HEALTH_HISTORY_MAX_ITEMS`` items and given the
    same TTL as the current health snapshot so stale histories expire.
    """
    cache = frappe.cache()
    key = _health_history_key(printer_key)
    cache.lpush(key, pickle.dumps(status))
    cache.ltrim(key, 0, HEALTH_HISTORY_MAX_ITEMS - 1)
    cache.expire(cache.make_key(key), HEALTH_TTL_SECONDS)


def get_health_history(printer_key: str) -> list[Any]:
    """Return the printer's recent health history (newest first)."""
    entries = frappe.cache().lrange(_health_history_key(printer_key), 0, -1) or []
    result = []
    for entry in entries:
        try:
            result.append(pickle.loads(entry))
        except Exception:
            # Defensive: skip corrupted entries rather than crashing.
            continue
    return result


# ---------------------------------------------------------------------------
# Health scheduler metadata
# ---------------------------------------------------------------------------

def update_health_meta(
    last_run_at: str | None = None,
    next_due_at: str | None = None,
    current_interval: int | None = None,
) -> None:
    """Store scheduler metadata such as last / next run times."""
    data = {
        "last_run_at": last_run_at,
        "next_due_at": next_due_at,
        "current_interval": current_interval,
    }
    frappe.cache().set_value(PREFIX_HEALTH_META, data, expires_in_sec=HEALTH_TTL_SECONDS)


def get_health_meta() -> dict[str, Any]:
    """Return scheduler metadata or an empty dict."""
    return frappe.cache().get_value(PREFIX_HEALTH_META) or {}
