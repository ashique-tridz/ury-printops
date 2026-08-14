import unittest

from ury_printops.cups.client import CUPSClient


class TestCUPSClient(unittest.TestCase):
	"""Basic integration tests against the local CUPS server."""

	def setUp(self) -> None:
		self.client = CUPSClient()

	def _pick_test_printer(self) -> str | None:
		result = self.client.get_printers()
		if not result.get("success"):
			return None
		printers = result.get("printers") or {}
		if not printers:
			return None
		# Prefer a non-physical queue such as PDF if one exists.
		for name in printers:
			if "pdf" in name.lower() or "test" in name.lower():
				return name
		return next(iter(printers))

	def test_local_connection(self) -> None:
		result = self.client.connect()
		self.assertTrue(result.get("success"), result)
		self.assertEqual(result.get("host"), self.client.host)
		self.assertEqual(result.get("port"), self.client.port)

	def test_get_printers(self) -> None:
		result = self.client.get_printers()
		self.assertTrue(result.get("success"), result)
		self.assertIsInstance(result.get("printers"), dict)

	def test_get_printer_attributes(self) -> None:
		printer = self._pick_test_printer()
		if not printer:
			self.skipTest("No CUPS printers are configured; cannot fetch printer attributes")

		result = self.client.get_printer_attributes(printer)
		self.assertTrue(result.get("success"), result)
		self.assertEqual(result.get("printer"), printer)
		self.assertIsInstance(result.get("attributes"), dict)
		self.assertIn("printer-state", result["attributes"])


if __name__ == "__main__":
	unittest.main()
