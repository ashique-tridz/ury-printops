"""Virtual DocType controller for transient printer health snapshots.

Data is backed by ``ury_printops.services.redis_state``. The logical primary key
(``name``) is derived as ``{cups_server}-{printer}`` so Frappe's form/list views
work without a MariaDB auto-increment column.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document

from ury_printops.services.redis_state import (
    delete_health_state,
    get_all_health_states,
    save_health_state,
)


class POSPrinterHealth(Document):
    @staticmethod
    def _name_for(cups_server: str, printer: str) -> str:
        return f"{cups_server}-{printer}"

    @staticmethod
    def _health_to_row(name: str, data: dict[str, Any]) -> frappe._dict:
        """Normalize a Redis health payload into a Frappe list/form row."""
        return frappe._dict(
            name=name,
            printer=data.get("printer"),
            host=data.get("host"),
            cups_server=data.get("cups_server"),
            cups_port=data.get("cups_port"),
            cups_state=data.get("cups_state"),
            accepting_jobs=bool(data.get("accepting_jobs")),
            state_reasons=data.get("state_reasons"),
            network_status=data.get("network_status"),
            packet_loss=data.get("packet_loss"),
            success_rate=data.get("success_rate"),
            health=data.get("health"),
            successful_checks=data.get("successful_checks"),
            failed_checks=data.get("failed_checks"),
            total_checks=data.get("total_checks"),
            last_checked_at=data.get("last_checked_at"),
            response_time_ms=data.get("response_time_ms"),
            creation=data.get("last_checked_at"),
            modified=data.get("last_checked_at"),
            owner=data.get("owner", "Administrator"),
            modified_by=data.get("modified_by", "Administrator"),
            docstatus=0,
        )

    def _find_by_name(self) -> dict[str, Any]:
        """Return the Redis data whose logical name matches ``self.name``."""
        for name, data in get_all_health_states().items():
            if name == self.name:
                return data
        raise frappe.DoesNotExistError

    def load_from_db(self):
        data = self._find_by_name()
        row = self._health_to_row(self.name, data)
        super(Document, self).__init__(row)

    @staticmethod
    def get_list(args) -> list[frappe._dict]:
        states = get_all_health_states()
        rows = [POSPrinterHealth._health_to_row(name, data) for name, data in states.items()]

        filters = args.get("filters") or {}
        rows = _apply_filters(rows, filters)

        order_by = args.get("order_by", "last_checked_at desc")
        rows = _apply_order(rows, order_by)

        start = _cint(args.get("start"))
        page_length = _cint(args.get("page_length")) or 20
        return rows[start : start + page_length]

    @staticmethod
    def get_count(args) -> int:
        rows = POSPrinterHealth.get_list({**args, "page_length": 0})
        return len(rows)

    @staticmethod
    def get_stats(args):
        return {}

    def db_insert(self, *args, **kwargs):
        data = self.get_valid_dict(convert_dates_to_str=True)
        cups_server = data.get("cups_server")
        printer = data.get("printer")
        if not cups_server or not printer:
            frappe.throw(_("cups_server and printer are required to store POS Printer Health."))
        name = self._name_for(cups_server, printer)
        save_health_state(name, data)
        row = self._health_to_row(name, data)
        self.name = row.name
        self.creation = row.creation
        self.modified = row.modified

    def db_update(self, *args, **kwargs):
        self.db_insert(*args, **kwargs)

    def delete(self, *args, **kwargs):
        delete_health_state(self.name)


def _cint(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _apply_filters(rows: list[frappe._dict], filters: dict[str, Any] | list[Any]) -> list[frappe._dict]:
    """Apply simple equality filters in Python.

    Supports:

    * ``{"field": "value"}`` dict style.
    * ``[["field", "value"]]`` list style.
    * ``[["field", ["=", "value"]]]`` operator style.
    * ``[["Doctype", "field", "=", "value"]]`` standard Frappe filter style.

    Other operators and complex expressions are ignored.
    """
    if not filters:
        return rows

    if isinstance(filters, dict):
        filters = list(filters.items())

    result = rows
    for entry in filters:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue

        # Standard Frappe filter: [Doctype, field, operator, value]
        if len(entry) == 4:
            field, operator, value = entry[1], entry[2], entry[3]
        else:
            field, raw_value = entry[0], entry[1]
            operator, value = "=", raw_value
            if isinstance(raw_value, (list, tuple)) and len(raw_value) == 2:
                operator, value = raw_value[0], raw_value[1]

        if operator != "=":
            continue
        result = [row for row in result if str(row.get(field)) == str(value)]

    return result


def _apply_order(rows: list[frappe._dict], order_by: str) -> list[frappe._dict]:
    """Apply a single-column ``order_by`` such as ``last_checked_at desc``."""
    if not order_by:
        return rows

    parts = order_by.strip().split()
    field = parts[0]
    reverse = len(parts) > 1 and parts[1].lower() == "desc"

    def _key(row: frappe._dict):
        val = row.get(field)
        if val is None:
            return ""
        return val

    try:
        return sorted(rows, key=_key, reverse=reverse)
    except Exception:
        return rows
