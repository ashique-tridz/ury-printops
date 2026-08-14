from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import ury_printops.cups.client as client_module
from ury_printops.cups.client import CUPSClient


class TestCUPSClientErrorPaths(unittest.TestCase):
    """Unit tests for CUPSClient error and edge-code paths.

    These tests mock ``pycups`` at the module level so they exercise the
    connection, IPP, and OS error handling without requiring a real CUPS server.
    """

    def setUp(self) -> None:
        # Ensure no cached real CUPS connection leaks between tests.
        CUPSClient._pool.clear()

    def tearDown(self) -> None:
        CUPSClient._pool.clear()

    def test_ok_and_error_helpers(self) -> None:
        error = CUPSClient._error("test_type", "test message")
        self.assertFalse(error["success"])
        self.assertEqual(error["error"]["type"], "test_type")
        self.assertEqual(error["error"]["message"], "test message")

        ok = CUPSClient._ok(printer_id="receipt", status="online")
        self.assertTrue(ok["success"])
        self.assertEqual(ok["printer_id"], "receipt")
        self.assertEqual(ok["status"], "online")

    def test_cups_available_when_pycups_missing(self) -> None:
        client = CUPSClient()
        with patch.object(client_module, "cups", None):
            result = client._cups_available()

        self.assertIsNotNone(result)
        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "missing_dependency")

    def test_connect_when_pycups_missing(self) -> None:
        client = CUPSClient()
        with patch.object(client_module, "cups", None):
            result = client.connect()

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "missing_dependency")

    def test_connect_reports_ipp_error(self) -> None:
        client = CUPSClient()
        mock_cups = Mock()
        mock_cups.IPPError = type("IPPError", (Exception,), {})
        mock_cups.Connection.side_effect = mock_cups.IPPError("auth failed")

        with patch.object(client_module, "cups", mock_cups):
            result = client.connect()

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "ipp_error")

    def test_connect_reports_os_error(self) -> None:
        client = CUPSClient()
        mock_cups = Mock()
        mock_cups.IPPError = type("IPPError", (Exception,), {})
        mock_cups.Connection.side_effect = OSError("connection refused")

        with patch.object(client_module, "cups", mock_cups):
            result = client.connect()

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "connection_failed")

    def test_connect_reports_unexpected_error(self) -> None:
        client = CUPSClient()
        mock_cups = Mock()
        mock_cups.IPPError = type("IPPError", (Exception,), {})
        mock_cups.Connection.side_effect = RuntimeError("boom")

        with patch.object(client_module, "cups", mock_cups):
            result = client.connect()

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "unexpected")

    def test_get_printers_reports_ipp_error(self) -> None:
        client = CUPSClient()
        mock_cups = Mock()
        mock_cups.IPPError = type("IPPError", (Exception,), {})
        mock_conn = Mock()
        mock_conn.getPrinters.side_effect = mock_cups.IPPError("server error")
        client._pool[client._key] = mock_conn

        with patch.object(client_module, "cups", mock_cups):
            result = client.get_printers()

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "ipp_error")

    def test_get_printers_reports_unexpected_error(self) -> None:
        client = CUPSClient()
        mock_conn = Mock()
        mock_conn.getPrinters.side_effect = RuntimeError("boom")
        client._pool[client._key] = mock_conn

        result = client.get_printers()

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "unexpected")

    def test_get_printer_attributes_reports_ipp_error(self) -> None:
        client = CUPSClient()
        mock_cups = Mock()
        mock_cups.IPPError = type("IPPError", (Exception,), {})
        mock_conn = Mock()
        mock_conn.getPrinterAttributes.side_effect = mock_cups.IPPError(
            "not found"
        )
        client._pool[client._key] = mock_conn

        with patch.object(client_module, "cups", mock_cups):
            result = client.get_printer_attributes("receipt")

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "ipp_error")

    def test_get_printer_attributes_reports_unexpected_error(self) -> None:
        client = CUPSClient()
        mock_conn = Mock()
        mock_conn.getPrinterAttributes.side_effect = RuntimeError("boom")
        client._pool[client._key] = mock_conn

        result = client.get_printer_attributes("receipt")

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["type"], "unexpected")


if __name__ == "__main__":
    unittest.main()
