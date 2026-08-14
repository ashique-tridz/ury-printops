"""Real-time event publishing for the URY printer subsystem.

This module is a thin wrapper around ``frappe.publish_realtime``.  It keeps the
rest of the application decoupled from Frappe's realtime API and provides a
single place to add defensive error handling, consistent event naming, and
selective room scoping.
"""

from __future__ import annotations

from typing import Any

import frappe


EVENT_PRINTER_HEALTH = "printer_health"


def publish_printer_health(printer_key: str, health_state: dict[str, Any]) -> None:
	"""Broadcast a printer health snapshot to all connected clients.

	:param printer_key: Fully-qualified printer identifier.
	:param health_state: JSON-serialisable dict with the current health snapshot.
	"""
	try:
		frappe.publish_realtime(
			event=EVENT_PRINTER_HEALTH,
			message={"printer_key": printer_key, "health": health_state},
		)
	except Exception:
		frappe.log_error(
			title="URY PrintOps: failed to publish printer_health",
			message=f"printer_key={printer_key}",
		)
