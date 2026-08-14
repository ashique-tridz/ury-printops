from __future__ import annotations

import uuid
from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from ury_printops.services.realtime import (
	EVENT_PRINTER_HEALTH,
	publish_printer_health,
)


class TestRealtimePublishing(FrappeTestCase):
	"""Unit tests for realtime publishing helpers.

	``frappe.publish_realtime`` is mocked so these tests do not require a running
	Socket.IO server.
	"""

	def setUp(self) -> None:
		self.run_id = uuid.uuid4().hex[:8]
		self.printer_key = f"cups-test-{self.run_id}:631/printers/receipt-{self.run_id}"

	@patch("ury_printops.services.realtime.frappe.publish_realtime")
	def test_publish_printer_health(self, mock_publish) -> None:
		health_state = {"status": "online", "checked_at": "2026-08-13T10:00:00"}

		publish_printer_health(self.printer_key, health_state)

		mock_publish.assert_called_once_with(
			event=EVENT_PRINTER_HEALTH,
			message={"printer_key": self.printer_key, "health": health_state},
		)

	@patch("ury_printops.services.realtime.frappe.log_error")
	@patch(
		"ury_printops.services.realtime.frappe.publish_realtime",
		side_effect=RuntimeError("socketio unavailable"),
	)
	def test_publish_printer_health_failure_is_swallowed(
		self, _mock_publish, mock_log_error
	) -> None:
		"""A realtime delivery failure must not propagate to the caller."""
		health_state = {"status": "offline"}

		publish_printer_health(self.printer_key, health_state)

		mock_log_error.assert_called_once()


if __name__ == "__main__":
	frappe.test()
