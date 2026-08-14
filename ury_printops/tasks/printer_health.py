"""Scheduled task that polls CUPS printers and publishes their health state.

The task is registered in ``hooks.py`` under ``scheduler_events["all"]`` so it is
invoked every minute.  It internally respects ``health_check_interval_minutes``
from ``POS Printer Settings`` and exits early when the interval has not elapsed.
"""

from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import frappe

from ury_printops.cups.client import CUPSClient
from ury_printops.services.realtime import publish_printer_health
from ury_printops.services.redis_state import (
    add_health_history,
    get_health_meta,
    save_health_state,
    update_health_meta,
)

# Internal cache key used to enforce the configurable health-check interval.
LAST_HEALTH_CHECK_TIME = "ury_printops:last_health_check_time"


def _get_settings() -> dict[str, Any]:
    """Return POS Printer Settings as a dict, defaulting to enabled/10 minutes."""
    try:
        doc = frappe.get_doc("POS Printer Settings")
        return {
            "enable_printer_health_monitoring": bool(
                doc.get("enable_printer_health_monitoring")
            ),
            "health_check_interval_minutes": int(doc.get("health_check_interval_minutes") or 10),
            "health_check_timeout_seconds": int(doc.get("health_check_timeout_seconds") or 5),
            "health_history_length": int(doc.get("health_history_length") or 100),
        }
    except Exception as exc:
        logger = frappe.logger("ury_printops")
        logger.warning(
            "Failed to load POS Printer Settings; using defaults. Error: %s", exc
        )
        return {
            "enable_printer_health_monitoring": True,
            "health_check_interval_minutes": 10,
            "health_check_timeout_seconds": 5,
            "health_history_length": 100,
        }


def _interval_elapsed(interval_minutes: int) -> bool:
    """Return True if the configured interval has passed since the last check."""
    cache = frappe.cache()
    last_run = cache.get_value(LAST_HEALTH_CHECK_TIME)
    if not last_run:
        return True

    now = datetime.now(timezone.utc)
    try:
        elapsed = (now - last_run).total_seconds() / 60.0
    except Exception:
        # If the stored value is malformed, allow the run to proceed.
        return True

    return elapsed >= interval_minutes


def _mark_checked() -> None:
    """Record the current UTC timestamp as the last health-check time."""
    frappe.cache().set_value(LAST_HEALTH_CHECK_TIME, datetime.now(timezone.utc))


def _extract_host_from_device_uri(device_uri: str | None) -> str | None:
    """Return the host portion of a CUPS device-uri, or None if unavailable.

    Examples:
        ``socket://192.168.1.10:9100`` -> ``192.168.1.10``
        ``ipp://printer.local:631/ipp`` -> ``printer.local``
    """
    if not device_uri:
        return None
    try:
        parsed = urlparse(device_uri)
        return parsed.hostname
    except Exception:
        return None


def _parse_packet_loss(ping_output: str) -> float:
    """Extract packet-loss percentage from ping stdout/stderr."""
    match = re.search(r"(\d+(?:\.\d+)?)%\s+packet loss", ping_output)
    if match:
        return float(match.group(1))
    return 100.0


def _health_from_success_rate(success_rate: float) -> str:
    """Classify link quality based on ping success rate."""
    if success_rate >= 98:
        return "Excellent"
    if success_rate >= 95:
        return "Good"
    return "Bad"


def _run_ping(host: str | None) -> dict[str, Any]:
    """Ping ``host`` and return packet_loss, success_rate, and health.

    If the host is missing or the ping command fails, the result reflects
    100% packet loss so the printer is reported as network-unhealthy.
    """
    packet_loss = 100.0

    if host:
        try:
            result = subprocess.run(
                ["ping", "-c", "5", "-W", "1", host],
                capture_output=True,
                text=True,
                timeout=15,
            )
            packet_loss = _parse_packet_loss(result.stdout + result.stderr)
        except Exception:
            packet_loss = 100.0

    success_rate = 100.0 - packet_loss
    return {
        "packet_loss": packet_loss,
        "success_rate": success_rate,
        "health": _health_from_success_rate(success_rate),
    }


def _build_health_state(printer_name: str, attributes: dict[str, Any]) -> dict[str, Any]:
    """Create a normalised health snapshot from CUPS printer attributes."""
    printer_state = attributes.get("printer-state", 0)
    accepting_jobs = attributes.get("printer-is-accepting-jobs", False)
    state_reasons = attributes.get("printer-state-reasons", [])
    if isinstance(state_reasons, str):
        state_reasons = [state_reasons]

    # CUPS printer-state values: 3=idle, 4=processing, 5=stopped.
    status = "offline" if printer_state == 5 else "online"

    device_uri = attributes.get("device-uri")
    host = _extract_host_from_device_uri(device_uri)
    ping_result = _run_ping(host)

    return {
        "printer_name": printer_name,
        "host": host,
        "status": status,
        "accepting_jobs": accepting_jobs,
        "printer_state": printer_state,
        "state_reasons": state_reasons,
        **ping_result,
        "last_checked_at": datetime.now(timezone.utc).isoformat(),
    }


def check_printers() -> None:
    """Poll the local CUPS server and persist/broadcast printer health.

    The function is designed to be invoked every minute by the Frappe scheduler.
    It guards itself with ``POS Printer Settings.enable_printer_health_monitoring``
    and ``health_check_interval_minutes`` so the actual CUPS polling frequency is
    configurable without changing ``hooks.py``.

    Each printer discovered in CUPS is published through ``publish_printer_health``
    and its state/history is stored in Redis via ``save_health_state`` and
    ``add_health_history``.
    """
    logger = frappe.logger("ury_printops")

    settings = _get_settings()
    if not settings["enable_printer_health_monitoring"]:
        logger.info("Printer health monitoring is disabled; skipping check.")
        return

    interval_minutes = settings["health_check_interval_minutes"]
    if not _interval_elapsed(interval_minutes):
        logger.debug("Health-check interval (%s minutes) has not elapsed; skipping.", interval_minutes)
        return

    client = CUPSClient()
    try:
        result = client.get_printers()
    except Exception as exc:
        logger.error("CUPS server is unreachable: %s", exc)
        update_health_meta(
            last_run_at=datetime.now(timezone.utc).isoformat(),
            current_interval=interval_minutes,
        )
        _mark_checked()
        return

    if not result.get("success"):
        error = result.get("error", {})
        logger.error(
            "Failed to fetch printers from CUPS: %s - %s",
            error.get("type", "unknown"),
            error.get("message", "no message"),
        )
        update_health_meta(
            last_run_at=datetime.now(timezone.utc).isoformat(),
            current_interval=interval_minutes,
        )
        _mark_checked()
        return

    printers = result.get("printers") or {}
    now = datetime.now(timezone.utc)

    for printer_name, attributes in printers.items():
        try:
            printer_key = f"{client.host}:{client.port}/printers/{printer_name}"
            health_state = _build_health_state(printer_name, attributes)

            save_health_state(printer_key, health_state)
            add_health_history(printer_key, health_state["status"])
            publish_printer_health(printer_key, health_state)
        except Exception as exc:
            logger.error("Error processing health for printer '%s': %s", printer_name, exc)
            continue

    update_health_meta(
        last_run_at=now.isoformat(),
        current_interval=interval_minutes,
    )
    _mark_checked()
    logger.info("Printer health check completed for %s printer(s).", len(printers))
