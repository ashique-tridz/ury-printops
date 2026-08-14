"""Whitelisted API surface for the POS Printer Health dashboard.

The dashboard consumes this endpoint so it can render the latest health
snapshots without needing to know the Redis key layout directly.
"""

from __future__ import annotations

from typing import Any

import frappe

from ury_printops.services.redis_state import get_all_health_states
from ury_printops.tasks.printer_health import LAST_HEALTH_CHECK_TIME


@frappe.whitelist()
def get_all_printer_health() -> list[dict[str, Any]]:
    """Return the current health snapshot for every tracked printer.

    Each item contains the printer key plus the raw health payload stored by
    :func:`ury_printops.tasks.printer_health.check_printers`.
    """
    states = get_all_health_states()

    if not states:
        # Redis is empty — run an on-demand health check now.
        # Delete the interval-guard key so check_printers() is not skipped.
        try:
            from ury_printops.tasks.printer_health import check_printers
            frappe.cache().delete_value(LAST_HEALTH_CHECK_TIME)
            check_printers()
        except Exception:
            frappe.logger("ury_printops").exception("On-demand check_printers failed")

        states = get_all_health_states()

    return [
        {
            "printer_key": printer_key,
            "printer_name": data.get("printer_name"),
            "host": data.get("host"),
            "status": data.get("status"),
            "accepting_jobs": bool(data.get("accepting_jobs")),
            "printer_state": data.get("printer_state"),
            "state_reasons": data.get("state_reasons") or [],
            "packet_loss": data.get("packet_loss"),
            "success_rate": data.get("success_rate"),
            "health": data.get("health"),
            "last_checked_at": data.get("last_checked_at"),
        }
        for printer_key, data in states.items()
    ]
