from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury_printops.services.redis_state import (
    delete_health_state,
    get_health_history,
    get_health_meta,
    get_health_state,
)
from ury_printops.tasks.printer_health import (
    LAST_HEALTH_CHECK_TIME,
    _build_health_state,
    _extract_host_from_device_uri,
    _get_settings,
    _health_from_success_rate,
    _interval_elapsed,
    _parse_packet_loss,
    _run_ping,
    check_printers,
)


class TestPrinterHealthTask(FrappeTestCase):
    """Unit tests for the scheduled printer health check.

    The CUPS client is fully mocked so these tests do not require pycups or a
    running CUPS server.  Redis-backed state assertions verify that health
    snapshots and histories are persisted and broadcast.
    """

    def setUp(self) -> None:
        self.run_id = uuid.uuid4().hex[:8]
        self.printer_name = f"receipt-{self.run_id}"
        self.printer_key = f"localhost:631/printers/{self.printer_name}"
        self._clear_health_keys()

    def tearDown(self) -> None:
        self._clear_health_keys()

    def _clear_health_keys(self) -> None:
        cache = frappe.cache()
        for pattern in [
            f"ury_printops:health:{self.printer_key}",
            f"ury_printops:health_history:{self.printer_key}",
            "ury_printops:health:meta",
            LAST_HEALTH_CHECK_TIME,
        ]:
            try:
                cache.delete_keys(pattern)
            except Exception:
                pass

    def _settings_doc(self, enabled: bool = True, interval: int = 1) -> Mock:
        """Return a mock POS Printer Settings document."""
        doc = Mock()
        doc.get.side_effect = lambda key, default=None: {
            "enable_printer_health_monitoring": enabled,
            "health_check_interval_minutes": interval,
            "health_check_timeout_seconds": 5,
            "health_history_length": 100,
        }.get(key, default)
        return doc

    def _mock_printers(self, state: int = 3, accepting: bool = True):
        """Return a patch context that mocks ``CUPSClient.get_printers``."""
        mock_client_class = Mock()
        mock_instance = mock_client_class.return_value
        mock_instance.host = "localhost"
        mock_instance.port = 631
        mock_instance.get_printers.return_value = {
            "success": True,
            "printers": {
                self.printer_name: {
                    "printer-state": state,
                    "printer-is-accepting-jobs": accepting,
                    "printer-state-reasons": ["none"],
                }
            },
        }
        return patch("ury_printops.tasks.printer_health.CUPSClient", mock_client_class)

    @patch("ury_printops.tasks.printer_health.frappe.get_doc")
    @patch("ury_printops.tasks.printer_health.publish_printer_health")
    def test_check_printers_saves_state_and_history(
        self, mock_publish, mock_get_doc
    ) -> None:
        mock_get_doc.return_value = self._settings_doc(enabled=True, interval=1)

        with self._mock_printers(state=3, accepting=True):
            check_printers()

        saved = get_health_state(self.printer_key)
        self.assertIsNotNone(saved)
        self.assertEqual(saved["status"], "online")
        self.assertEqual(saved["accepting_jobs"], True)
        self.assertEqual(saved["printer_state"], 3)
        self.assertEqual(saved["printer_name"], self.printer_name)

        history = get_health_history(self.printer_key)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0], "online")

        mock_publish.assert_called_once()
        args, _kwargs = mock_publish.call_args
        self.assertEqual(args[0], self.printer_key)
        self.assertEqual(args[1]["status"], "online")

    @patch("ury_printops.tasks.printer_health.frappe.get_doc")
    @patch("ury_printops.tasks.printer_health.publish_printer_health")
    def test_check_printers_offline_when_stopped(
        self, mock_publish, mock_get_doc
    ) -> None:
        mock_get_doc.return_value = self._settings_doc(enabled=True, interval=1)

        with self._mock_printers(state=5, accepting=False):
            check_printers()

        saved = get_health_state(self.printer_key)
        self.assertEqual(saved["status"], "offline")
        self.assertEqual(saved["accepting_jobs"], False)

        history = get_health_history(self.printer_key)
        self.assertEqual(history[0], "offline")

    @patch("ury_printops.tasks.printer_health.frappe.get_doc")
    def test_check_printers_disabled_returns_early(self, mock_get_doc) -> None:
        mock_get_doc.return_value = self._settings_doc(enabled=False, interval=1)

        with self._mock_printers():
            check_printers()

        self.assertIsNone(get_health_state(self.printer_key))
        self.assertEqual(get_health_history(self.printer_key), [])

    @patch("ury_printops.tasks.printer_health.frappe.get_doc")
    def test_check_printers_respects_interval(self, mock_get_doc) -> None:
        mock_get_doc.return_value = self._settings_doc(enabled=True, interval=5)
        cache = frappe.cache()
        cache.set_value(LAST_HEALTH_CHECK_TIME, datetime.now(timezone.utc) - timedelta(minutes=2))

        with self._mock_printers():
            check_printers()

        # 2 minutes elapsed < 5 minute interval, so no printers should be polled.
        self.assertIsNone(get_health_state(self.printer_key))

    @patch("ury_printops.tasks.printer_health.frappe.get_doc")
    def test_check_printers_runs_after_interval(self, mock_get_doc) -> None:
        mock_get_doc.return_value = self._settings_doc(enabled=True, interval=5)
        cache = frappe.cache()
        cache.set_value(LAST_HEALTH_CHECK_TIME, datetime.now(timezone.utc) - timedelta(minutes=6))

        with self._mock_printers():
            check_printers()

        self.assertIsNotNone(get_health_state(self.printer_key))

    @patch("ury_printops.tasks.printer_health.frappe.get_doc")
    def test_check_printers_handles_cups_failure(self, mock_get_doc) -> None:
        mock_get_doc.return_value = self._settings_doc(enabled=True, interval=1)
        mock_client_class = Mock()
        mock_instance = mock_client_class.return_value
        mock_instance.get_printers.return_value = {
            "success": False,
            "error": {"type": "connection_failed", "message": "CUPS down"},
        }

        with patch("ury_printops.tasks.printer_health.CUPSClient", mock_client_class):
            check_printers()

        self.assertIsNone(get_health_state(self.printer_key))
        meta = get_health_meta()
        self.assertIsNotNone(meta.get("last_run_at"))

    @patch("ury_printops.tasks.printer_health.frappe.get_doc")
    def test_check_printers_handles_unreachable_cups_exception(
        self, mock_get_doc
    ) -> None:
        mock_get_doc.return_value = self._settings_doc(enabled=True, interval=1)
        mock_client_class = Mock()
        mock_instance = mock_client_class.return_value
        mock_instance.get_printers.side_effect = OSError("Connection refused")

        with patch("ury_printops.tasks.printer_health.CUPSClient", mock_client_class):
            check_printers()

        self.assertIsNone(get_health_state(self.printer_key))
        meta = get_health_meta()
        self.assertIsNotNone(meta.get("last_run_at"))

    @patch(
        "ury_printops.tasks.printer_health.frappe.get_doc",
        side_effect=Exception("settings unavailable"),
    )
    def test_get_settings_defaults_on_failure(self, _mock_get_doc) -> None:
        settings = _get_settings()
        self.assertTrue(settings["enable_printer_health_monitoring"])
        self.assertEqual(settings["health_check_interval_minutes"], 10)
        self.assertEqual(settings["health_check_timeout_seconds"], 5)
        self.assertEqual(settings["health_history_length"], 100)

    def test_interval_elapsed_with_malformed_last_run(self) -> None:
        cache = frappe.cache()
        cache.set_value(LAST_HEALTH_CHECK_TIME, "not-a-datetime")
        try:
            self.assertTrue(_interval_elapsed(10))
        finally:
            cache.delete_value(LAST_HEALTH_CHECK_TIME)

    def test_interval_elapsed_when_no_last_run(self) -> None:
        cache = frappe.cache()
        cache.delete_value(LAST_HEALTH_CHECK_TIME)
        self.assertTrue(_interval_elapsed(10))

    def test_build_health_state_offline_stopped(self) -> None:
        state = _build_health_state(
            "receipt",
            {
                "printer-state": 5,
                "printer-is-accepting-jobs": False,
                "printer-state-reasons": "media-empty",
            },
        )
        self.assertEqual(state["status"], "offline")
        self.assertFalse(state["accepting_jobs"])
        self.assertEqual(state["state_reasons"], ["media-empty"])

    def test_build_health_state_reasons_as_list(self) -> None:
        state = _build_health_state(
            "receipt",
            {
                "printer-state": 3,
                "printer-is-accepting-jobs": True,
                "printer-state-reasons": ["none"],
            },
        )
        self.assertEqual(state["status"], "online")
        self.assertEqual(state["state_reasons"], ["none"])

    @patch("ury_printops.tasks.printer_health.frappe.get_doc")
    @patch("ury_printops.tasks.printer_health.save_health_state")
    def test_check_printers_continues_on_printer_exception(
        self, mock_save, mock_get_doc
    ) -> None:
        """An exception while processing one printer must not abort the loop."""
        mock_get_doc.return_value = self._settings_doc(enabled=True, interval=1)
        mock_save.side_effect = RuntimeError("redis write failed")

        with self._mock_printers(state=3, accepting=True):
            check_printers()

        # No health state should be persisted, but the task should finish cleanly.
        self.assertIsNone(get_health_state(self.printer_key))

    def test_extract_host_from_device_uri(self) -> None:
        self.assertEqual(
            _extract_host_from_device_uri("socket://192.168.1.10:9100"),
            "192.168.1.10",
        )
        self.assertEqual(
            _extract_host_from_device_uri("ipp://printer.local:631/ipp"),
            "printer.local",
        )
        self.assertIsNone(_extract_host_from_device_uri(""))
        self.assertIsNone(_extract_host_from_device_uri(None))

    def test_parse_packet_loss(self) -> None:
        self.assertEqual(
            _parse_packet_loss("5 packets transmitted, 5 received, 0% packet loss"),
            0.0,
        )
        self.assertEqual(
            _parse_packet_loss("5 packets transmitted, 0 received, 100% packet loss"),
            100.0,
        )
        self.assertEqual(_parse_packet_loss("garbage output"), 100.0)

    def test_health_from_success_rate(self) -> None:
        self.assertEqual(_health_from_success_rate(100), "Excellent")
        self.assertEqual(_health_from_success_rate(98), "Excellent")
        self.assertEqual(_health_from_success_rate(96), "Good")
        self.assertEqual(_health_from_success_rate(95), "Good")
        self.assertEqual(_health_from_success_rate(94.9), "Bad")
        self.assertEqual(_health_from_success_rate(0), "Bad")

    @patch("ury_printops.tasks.printer_health.subprocess.run")
    def test_run_ping_success(self, mock_run) -> None:
        mock_run.return_value = Mock(
            stdout="5 packets transmitted, 5 received, 0% packet loss",
            stderr="",
        )
        result = _run_ping("192.168.1.10")
        self.assertEqual(result["packet_loss"], 0.0)
        self.assertEqual(result["success_rate"], 100.0)
        self.assertEqual(result["health"], "Excellent")
        mock_run.assert_called_once()
        args, _kwargs = mock_run.call_args
        self.assertEqual(args[0][:3], ["ping", "-c", "5"])

    @patch("ury_printops.tasks.printer_health.subprocess.run")
    def test_run_ping_failure(self, mock_run) -> None:
        mock_run.side_effect = OSError("ping not found")
        result = _run_ping("192.168.1.10")
        self.assertEqual(result["packet_loss"], 100.0)
        self.assertEqual(result["success_rate"], 0.0)
        self.assertEqual(result["health"], "Bad")

    def test_build_health_state_includes_ping_metrics(self) -> None:
        with patch(
            "ury_printops.tasks.printer_health._run_ping",
            return_value={
                "packet_loss": 0.0,
                "success_rate": 100.0,
                "health": "Excellent",
            },
        ):
            state = _build_health_state(
                "receipt",
                {
                    "printer-state": 3,
                    "printer-is-accepting-jobs": True,
                    "printer-state-reasons": ["none"],
                    "device-uri": "socket://192.168.1.10:9100",
                },
            )
        self.assertEqual(state["host"], "192.168.1.10")
        self.assertEqual(state["packet_loss"], 0.0)
        self.assertEqual(state["success_rate"], 100.0)
        self.assertEqual(state["health"], "Excellent")


if __name__ == "__main__":
    frappe.test()
