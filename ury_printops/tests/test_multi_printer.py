"""Tests for multi-printer health monitoring (e.g. 5 simultaneous printers)."""

from __future__ import annotations

from unittest.mock import patch, MagicMock

import frappe
from frappe.tests.utils import FrappeTestCase

from ury_printops.api.health_ui import get_all_printer_health
from ury_printops.services.redis_state import (
    delete_health_state,
    get_all_health_states,
    save_health_state,
)
from ury_printops.tasks.printer_health import check_printers, LAST_HEALTH_CHECK_TIME


class TestMultiPrinterHealth(FrappeTestCase):
    def setUp(self) -> None:
        super().setUp()
        # Clean up existing health states
        states = get_all_health_states()
        for key in states:
            delete_health_state(key)
        frappe.cache().delete_value(LAST_HEALTH_CHECK_TIME)

    def tearDown(self) -> None:
        states = get_all_health_states()
        for key in states:
            delete_health_state(key)
        frappe.cache().delete_value(LAST_HEALTH_CHECK_TIME)
        super().tearDown()

    def test_save_and_retrieve_five_printers(self) -> None:
        """Verify that 5 printers can be stored in Redis and returned by API."""
        printers_data = [
            ("p1_receipt", "192.168.1.101", "online", True, 3, [], 0.0, 100.0, "Excellent"),
            ("p2_kitchen", "192.168.1.102", "online", True, 3, [], 2.0, 98.0, "Excellent"),
            ("p3_bar", "192.168.1.103", "online", False, 4, ["processing"], 4.0, 96.0, "Good"),
            ("p4_kot", "192.168.1.104", "offline", False, 5, ["door-open"], 10.0, 90.0, "Bad"),
            ("p5_backup", "192.168.1.105", "offline", False, 5, ["offline"], 100.0, 0.0, "Unreachable"),
        ]

        for name, host, status, accepting, state, reasons, loss, success, health in printers_data:
            key = f"localhost:631/printers/{name}"
            payload = {
                "printer_name": name,
                "host": host,
                "status": status,
                "accepting_jobs": accepting,
                "printer_state": state,
                "state_reasons": reasons,
                "packet_loss": loss,
                "success_rate": success,
                "health": health,
                "last_checked_at": "2026-08-14T12:00:00Z",
            }
            save_health_state(key, payload)

        # 1. Check Redis get_all_health_states
        states = get_all_health_states()
        self.assertEqual(len(states), 5)

        # 2. Check API response get_all_printer_health
        api_result = get_all_printer_health()
        self.assertEqual(len(api_result), 5)

        printer_names = {p["printer_name"] for p in api_result}
        self.assertEqual(
            printer_names,
            {"p1_receipt", "p2_kitchen", "p3_bar", "p4_kot", "p5_backup"},
        )

        # Verify individual attributes of a specific printer (e.g. p3_bar)
        p3 = next(p for p in api_result if p["printer_name"] == "p3_bar")
        self.assertEqual(p3["health"], "Good")
        self.assertEqual(p3["success_rate"], 96.0)
        self.assertEqual(p3["packet_loss"], 4.0)
        self.assertFalse(p3["accepting_jobs"])

    @patch("ury_printops.tasks.printer_health._run_ping")
    @patch("ury_printops.tasks.printer_health.CUPSClient")
    def test_check_printers_with_five_cups_printers(
        self, mock_cups_cls: MagicMock, mock_ping: MagicMock
    ) -> None:
        """Verify check_printers() discovers 5 CUPS printers and persists all 5."""
        mock_client = MagicMock()
        mock_client.host = "localhost"
        mock_client.port = 631
        mock_client.get_printers.return_value = {
            "success": True,
            "printers": {
                "p1": {"printer-state": 3, "printer-is-accepting-jobs": True, "device-uri": "ipp://192.168.1.101/ipp/print"},
                "p2": {"printer-state": 3, "printer-is-accepting-jobs": True, "device-uri": "ipp://192.168.1.102/ipp/print"},
                "p3": {"printer-state": 4, "printer-is-accepting-jobs": False, "device-uri": "ipp://192.168.1.103/ipp/print"},
                "p4": {"printer-state": 5, "printer-is-accepting-jobs": False, "device-uri": "ipp://192.168.1.104/ipp/print"},
                "p5": {"printer-state": 5, "printer-is-accepting-jobs": False, "device-uri": "ipp://192.168.1.105/ipp/print"},
            },
        }
        mock_cups_cls.return_value = mock_client

        mock_ping.return_value = {
            "packet_loss": 0.0,
            "success_rate": 100.0,
            "health": "Excellent",
        }

        # Run check_printers
        check_printers()

        # Check API returns all 5 printers
        result = get_all_printer_health()
        self.assertEqual(len(result), 5)
        names = [p["printer_name"] for p in result]
        self.assertCountEqual(names, ["p1", "p2", "p3", "p4", "p5"])
