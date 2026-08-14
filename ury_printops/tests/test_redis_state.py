from __future__ import annotations

import time
import uuid

import frappe
from frappe.tests.utils import FrappeTestCase

from ury_printops.services.redis_state import (
    PREFIX_HEALTH_META,
    add_health_history,
    delete_health_state,
    get_all_health_states,
    get_health_history,
    get_health_meta,
    get_health_state,
    save_health_state,
    update_health_meta,
)


class TestHealthState(FrappeTestCase):
    """Unit tests for the Redis-backed printer health state abstractions.

    These tests assume a running Frappe site with a reachable Redis cache.
    Each test uses UUID-scoped keys so parallel runs do not collide.
    """

    def setUp(self) -> None:
        self.run_id = uuid.uuid4().hex[:8]
        self.printer_key = f"test-printer-{self.run_id}"

    def test_save_and_get_health_state(self) -> None:
        snapshot = {
            "status": "online",
            "printer_state": "idle",
            "checked_at": "2026-08-13T10:00:00",
        }
        save_health_state(self.printer_key, snapshot)

        result = get_health_state(self.printer_key)

        self.assertEqual(result, snapshot)

    def test_health_history_order_and_bound(self) -> None:
        for i in range(110):
            add_health_history(self.printer_key, {"status": f"s{i}"})

        history = get_health_history(self.printer_key)

        self.assertEqual(len(history), 100)
        # lpush adds to the head, so the most recent entry is first.
        self.assertEqual(history[0]["status"], "s109")
        self.assertEqual(history[-1]["status"], "s10")

    def test_health_meta(self) -> None:
        update_health_meta(
            last_run_at="2026-08-13T10:00:00",
            next_due_at="2026-08-13T10:01:00",
            current_interval=60,
        )

        meta = get_health_meta()

        self.assertEqual(meta["last_run_at"], "2026-08-13T10:00:00")
        self.assertEqual(meta["next_due_at"], "2026-08-13T10:01:00")
        self.assertEqual(meta["current_interval"], 60)

    def test_health_meta_partial_update(self) -> None:
        update_health_meta(last_run_at="2026-08-13T10:00:00")
        meta = get_health_meta()
        self.assertEqual(meta["last_run_at"], "2026-08-13T10:00:00")
        self.assertIsNone(meta["next_due_at"])
        self.assertIsNone(meta["current_interval"])

    def test_get_all_health_states(self) -> None:
        snapshot = {"status": "online", "checked_at": "2026-08-13T10:00:00"}
        save_health_state(self.printer_key, snapshot)

        states = get_all_health_states()

        self.assertIn(self.printer_key, states)
        self.assertEqual(states[self.printer_key], snapshot)

    def test_get_all_health_states_excludes_meta(self) -> None:
        update_health_meta(last_run_at="2026-08-13T10:00:00")
        states = get_all_health_states()
        self.assertNotIn(PREFIX_HEALTH_META, states)

    def test_get_all_health_states_defensive_on_exception(self) -> None:
        save_health_state(self.printer_key, {"status": "ok"})
        cache = frappe.cache()

        original_get_value = cache.get_value
        def _failing_get_value(key, *args, **kwargs):
            if self.printer_key in key:
                raise RuntimeError("redis read failed")
            return original_get_value(key, *args, **kwargs)

        try:
            cache.get_value = _failing_get_value
            states = get_all_health_states()
        finally:
            cache.get_value = original_get_value

        self.assertIsInstance(states, dict)

    def test_delete_health_state(self) -> None:
        save_health_state(self.printer_key, {"status": "to-delete"})
        delete_health_state(self.printer_key)
        self.assertIsNone(get_health_state(self.printer_key))

    def test_get_health_history_corrupted_entry_skipped(self) -> None:
        cache = frappe.cache()
        key = f"ury_printops:health_history:{self.printer_key}"
        cache.lpush(key, b"not-pickled-bytes")
        cache.expire(cache.make_key(key), 60)

        try:
            history = get_health_history(self.printer_key)
            self.assertEqual(history, [])
        finally:
            cache.delete_keys(f"ury_printops:health_history:{self.printer_key}")

    def test_get_health_history_missing(self) -> None:
        self.assertEqual(get_health_history(f"NO-SUCH-{self.run_id}"), [])

    def test_get_all_health_states_skips_meta(self) -> None:
        """The scheduler metadata key must not be treated as a printer state."""
        cache = frappe.cache()
        meta_key = cache.make_key("ury_printops:health:meta")
        cache.set_value(meta_key, {"last_run_at": "2026-08-13T10:00:00"}, expires_in_sec=60)

        try:
            states = get_all_health_states()
            self.assertNotIn("ury_printops:health:meta", states)
        finally:
            cache.delete_value(meta_key)

    def tearDown(self) -> None:
        """Clean up the transient keys created by this test run."""
        cache = frappe.cache()
        patterns = [
            f"ury_printops:health:{self.printer_key}",
            f"ury_printops:health_history:{self.printer_key}",
        ]
        for pattern in patterns:
            try:
                cache.delete_keys(pattern)
            except Exception:
                pass
        try:
            cache.delete_keys(f"{PREFIX_HEALTH_META}*")
        except Exception:
            pass
