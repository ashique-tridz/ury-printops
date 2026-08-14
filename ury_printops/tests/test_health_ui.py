from __future__ import annotations

import uuid

import frappe
from frappe.tests.utils import FrappeTestCase

from ury_printops.api.health_ui import get_all_printer_health
from ury_printops.services.redis_state import (
    delete_health_state,
    save_health_state,
)


class TestHealthUI(FrappeTestCase):
    """Unit tests for the printer-health dashboard API."""

    def setUp(self) -> None:
        self.run_id = uuid.uuid4().hex[:8]
        self.printer_key = f"health-test-{self.run_id}"

    def tearDown(self) -> None:
        delete_health_state(self.printer_key)

    def test_get_all_printer_health(self) -> None:
        snapshot = {
            "printer_name": f"receipt-{self.run_id}",
            "host": "192.168.1.10",
            "status": "online",
            "accepting_jobs": True,
            "printer_state": 3,
            "state_reasons": ["none"],
            "packet_loss": 0.0,
            "success_rate": 100.0,
            "health": "Excellent",
            "last_checked_at": "2026-08-13T10:00:00",
        }
        save_health_state(self.printer_key, snapshot)

        rows = get_all_printer_health()

        matched = [row for row in rows if row["printer_key"] == self.printer_key]
        self.assertEqual(len(matched), 1)
        row = matched[0]
        self.assertEqual(row["printer_name"], snapshot["printer_name"])
        self.assertEqual(row["host"], snapshot["host"])
        self.assertEqual(row["status"], "online")
        self.assertTrue(row["accepting_jobs"])
        self.assertEqual(row["printer_state"], 3)
        self.assertEqual(row["state_reasons"], ["none"])
        self.assertEqual(row["packet_loss"], 0.0)
        self.assertEqual(row["success_rate"], 100.0)
        self.assertEqual(row["health"], "Excellent")
        self.assertEqual(row["last_checked_at"], snapshot["last_checked_at"])

    def test_get_all_printer_health_empty(self) -> None:
        rows = get_all_printer_health()
        self.assertIsInstance(rows, list)
        self.assertEqual(
            [row for row in rows if row.get("printer_key", "").startswith("health-test-")],
            [],
        )


if __name__ == "__main__":
    frappe.test()
