# Copyright (c) 2026, Tridz and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class POSPrinterSettings(Document):
    def validate(self):
        if not self.enable_printer_health_monitoring:
            return

        if flt(self.health_check_interval_minutes, 0) < 1:
            frappe.throw(_("Health Check Interval must be at least 1 minute."))

        if flt(self.health_check_timeout_seconds, 0) < 1:
            frappe.throw(_("Health Check Timeout must be at least 1 second."))

        if flt(self.health_history_length, 0) < 1:
            frappe.throw(_("Health History Length must be at least 1."))
