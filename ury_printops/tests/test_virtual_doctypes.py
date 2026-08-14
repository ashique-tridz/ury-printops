from __future__ import annotations

import uuid

import frappe
from frappe.model.virtual_doctype import validate_controller
from frappe.tests.utils import FrappeTestCase

from ury_printops.services.redis_state import (
    delete_health_state,
    get_health_state,
    save_health_state,
)
from ury_printops.ury_printops.doctype.pos_printer_health.pos_printer_health import (
    POSPrinterHealth,
)


class TestVirtualDocTypes(FrappeTestCase):
    """Integration tests for the Virtual DocType controllers.

    These tests exercise ``frappe.get_list`` / ``frappe.client.get_count`` /
    ``frappe.get_doc`` / ``doc.delete`` against transient Redis-backed state.
    """

    def setUp(self) -> None:
        self.run_id = uuid.uuid4().hex[:8]
        self.server = f"test-cups-{self.run_id}"
        self.printer = f"receipt-{self.run_id}"
        self.health_name = f"{self.server}-{self.printer}"

        save_health_state(
            self.health_name,
            {
                "printer": self.printer,
                "cups_server": self.server,
                "host": "192.168.1.50",
                "cups_port": 631,
                "cups_state": "idle",
                "accepting_jobs": True,
                "state_reasons": "none",
                "network_status": "online",
                "success_rate": 98.5,
                "health": "healthy",
                "successful_checks": 98,
                "failed_checks": 2,
                "total_checks": 100,
                "last_checked_at": "2026-08-13T10:05:00",
                "response_time_ms": 120,
            },
        )

    def tearDown(self) -> None:
        delete_health_state(self.health_name)

    def test_controllers_validate(self) -> None:
        validate_controller("POS Printer Health")

    def test_pos_printer_health_get_list(self) -> None:
        rows = frappe.get_list("POS Printer Health", limit_page_length=20)
        self.assertTrue(any(row.name == self.health_name for row in rows))

    def test_pos_printer_health_get_count(self) -> None:
        count = frappe.client.get_count("POS Printer Health")
        self.assertGreaterEqual(count, 1)

    def test_pos_printer_health_get_doc(self) -> None:
        doc = frappe.get_doc("POS Printer Health", self.health_name)
        self.assertEqual(doc.printer, self.printer)
        self.assertEqual(doc.health, "healthy")

    def test_pos_printer_health_delete(self) -> None:
        doc = frappe.get_doc("POS Printer Health", self.health_name)
        doc.delete()
        self.assertIsNone(get_health_state(self.health_name))

    def test_pos_printer_health_insert_and_delete(self) -> None:
        name = f"{self.server}-new-printer"
        doc = frappe.get_doc(
            {
                "doctype": "POS Printer Health",
                "name": "temp",
                "printer": "new-printer",
                "cups_server": self.server,
                "cups_port": 631,
                "health": "healthy",
            }
        )
        doc.insert()
        self.assertEqual(doc.name, name)
        self.assertIsNotNone(get_health_state(name))
        doc.delete()
        self.assertIsNone(get_health_state(name))

    def test_pos_printer_health_list_filter(self) -> None:
        rows = frappe.get_list(
            "POS Printer Health",
            filters={"health": "healthy"},
            limit_page_length=20,
        )
        self.assertTrue(any(row.name == self.health_name for row in rows))

    def test_pos_printer_health_get_stats(self) -> None:
        from ury_printops.ury_printops.doctype.pos_printer_health.pos_printer_health import (
            POSPrinterHealth,
        )

        self.assertEqual(POSPrinterHealth.get_stats({}), {})
