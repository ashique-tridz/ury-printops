"""Dedicated CUPS abstraction layer using pycups.

All interaction with the ``pycups`` library is intentionally kept inside this
module so the rest of the application only deals with plain Python dicts and
structured error responses.
"""

from __future__ import annotations

import threading
from typing import Any

try:
	import cups
except ImportError:
	cups = None  # type: ignore


if cups is not None:
	_DEFAULT_HOST = cups.getServer() or "localhost"
	_DEFAULT_PORT = int(cups.getPort() or 631)
else:
	_DEFAULT_HOST = "localhost"
	_DEFAULT_PORT = 631


class CUPSClient:
	"""Thin, stateful wrapper around a pycups connection.

	Connections are cached by ``(host, port)`` so individual print jobs do not
	create a brand new CUPS connection every time.
	"""

	_pool: dict[tuple[str, int], Any] = {}
	_pool_lock = threading.Lock()

	def __init__(self, host: str | None = None, port: int | None = None) -> None:
		self.host = host or _DEFAULT_HOST
		self.port = int(port or _DEFAULT_PORT)
		self._key = (self.host, self.port)

	def _cups_available(self) -> dict[str, Any] | None:
		"""Return an error dict if pycups is not installed."""
		if cups is None:
			return self._error("missing_dependency", "pycups is not installed in the Python environment")
		return None

	@staticmethod
	def _error(error_type: str, message: str) -> dict[str, Any]:
		return {"success": False, "error": {"type": error_type, "message": message}}

	@staticmethod
	def _ok(**payload: Any) -> dict[str, Any]:
		result: dict[str, Any] = {"success": True}
		result.update(payload)
		return result

	def _get_connection(self) -> tuple[Any | None, dict[str, Any] | None]:
		"""Return a cached connection or create one, plus an optional error."""
		missing = self._cups_available()
		if missing:
			return None, missing

		with self._pool_lock:
			conn = self._pool.get(self._key)
			if conn is not None:
				return conn, None

		try:
			conn = cups.Connection(host=self.host, port=self.port)
		except cups.IPPError as exc:
			return None, self._error("ipp_error", f"CUPS IPP error for {self.host}:{self.port}: {exc}")
		except OSError as exc:
			return None, self._error("connection_failed", f"Could not connect to {self.host}:{self.port}: {exc}")
		except Exception as exc:
			return None, self._error("unexpected", f"Unexpected error connecting to CUPS: {exc}")

		with self._pool_lock:
			self._pool[self._key] = conn
		return conn, None

	def connect(self) -> dict[str, Any]:
		"""Establish (or reuse) the CUPS connection for this host/port."""
		conn, err = self._get_connection()
		if err:
			return err
		return self._ok(
			host=self.host,
			port=self.port,
			message="CUPS connection established or reused",
		)

	def get_printers(self) -> dict[str, Any]:
		"""Fetch the list of printers from the CUPS server."""
		conn, err = self._get_connection()
		if err:
			return err

		try:
			printers = conn.getPrinters()
		except cups.IPPError as exc:
			return self._error("ipp_error", f"Failed to fetch printers: {exc}")
		except Exception as exc:
			return self._error("unexpected", f"Failed to fetch printers: {exc}")

		return self._ok(printers=printers)

	def get_printer_attributes(
		self,
		printer_name: str,
		requested_attributes: list[str] | None = None,
	) -> dict[str, Any]:
		"""Fetch attributes for a specific printer queue."""
		conn, err = self._get_connection()
		if err:
			return err

		attrs = requested_attributes or ["all"]
		try:
			attributes = conn.getPrinterAttributes(name=printer_name, requested_attributes=attrs)
		except cups.IPPError as exc:
			return self._error("ipp_error", f"Failed to fetch attributes for '{printer_name}': {exc}")
		except Exception as exc:
			return self._error("unexpected", f"Failed to fetch printer attributes: {exc}")

		return self._ok(printer=printer_name, attributes=attributes)

