from __future__ import annotations

import logging
import os
import tempfile
import time
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import src.logger as logger_module
from src.logger import (
    LocalizedFormatter,
    RunContextFilter,
    end_lifecycle_run,
    get_log_timezone,
    get_module_logger,
    get_recent_lifecycle_runs,
    read_module_log,
    start_lifecycle_run,
)


class TestLogger(unittest.TestCase):
    def setUp(self):
        self.orig_tz = os.environ.get("LOG_TIMEZONE")
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

        # Re-point log paths to temp directory for isolated testing
        self.orig_log_dir = logger_module.LOG_DIR
        self.orig_mod_log_dir = logger_module.MODULE_LOG_DIR
        self.orig_audit_file = logger_module.AUDIT_LOG_FILE
        self.orig_lifecycle_file = logger_module.LIFECYCLE_JSONL_FILE

        logger_module.LOG_DIR = self.temp_path
        logger_module.MODULE_LOG_DIR = self.temp_path / "modules"
        logger_module.AUDIT_LOG_FILE = self.temp_path / "audit.log"
        logger_module.LIFECYCLE_JSONL_FILE = self.temp_path / "lifecycle.jsonl"

    def tearDown(self):
        logger_module.LOG_DIR = self.orig_log_dir
        logger_module.MODULE_LOG_DIR = self.orig_mod_log_dir
        logger_module.AUDIT_LOG_FILE = self.orig_audit_file
        logger_module.LIFECYCLE_JSONL_FILE = self.orig_lifecycle_file

        if self.orig_tz:
            os.environ["LOG_TIMEZONE"] = self.orig_tz
        else:
            os.environ.pop("LOG_TIMEZONE", None)
        self.temp_dir.cleanup()

    def test_timezone_default_and_override(self):
        os.environ.pop("LOG_TIMEZONE", None)
        self.assertEqual(get_log_timezone(), ZoneInfo("Asia/Kolkata"))

        os.environ["LOG_TIMEZONE"] = "America/New_York"
        self.assertEqual(get_log_timezone(), ZoneInfo("America/New_York"))

        os.environ["LOG_TIMEZONE"] = "Invalid/Timezone_Name"
        self.assertEqual(get_log_timezone(), ZoneInfo("UTC"))

    def test_localized_formatter_contains_timezone_abbreviation(self):
        os.environ["LOG_TIMEZONE"] = "Asia/Kolkata"
        formatter = LocalizedFormatter("%(asctime)s | %(message)s")
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="test event",
            args=(),
            exc_info=None,
        )
        formatted = formatter.format(record)
        self.assertIn("IST", formatted)
        self.assertIn("test event", formatted)

    def test_lifecycle_run_creates_audit_and_jsonl(self):
        ctx = start_lifecycle_run(action="TEST_ACTION", source="test_runner")
        self.assertTrue(ctx.run_id.startswith("run_"))
        self.assertEqual(ctx.source, "test_runner")
        self.assertEqual(ctx.action, "TEST_ACTION")

        # Verify filter injects context
        test_logger = get_module_logger("test_lifecycle", log_dir=logger_module.MODULE_LOG_DIR)
        test_logger.info("Lifecycle message within active run")

        time.sleep(0.05)
        end_lifecycle_run(
            ctx,
            status="SUCCESS",
            items_count=3,
            total_amount_inr=512.50,
            details="All test assertions verified",
        )

        self.assertTrue(logger_module.AUDIT_LOG_FILE.exists())
        self.assertTrue(logger_module.LIFECYCLE_JSONL_FILE.exists())

        audit_text = logger_module.AUDIT_LOG_FILE.read_text(encoding="utf-8")
        self.assertIn("LIFECYCLE START", audit_text)
        self.assertIn("LIFECYCLE END", audit_text)
        self.assertIn("TEST_ACTION", audit_text)
        self.assertIn("512.50", audit_text)

        runs = get_recent_lifecycle_runs(limit=10)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["run_id"], ctx.run_id)
        self.assertEqual(runs[0]["status"], "SUCCESS")
        self.assertEqual(runs[0]["items_count"], 3)
        self.assertEqual(runs[0]["total_amount_inr"], 512.50)
        self.assertGreater(runs[0]["duration_seconds"], 0.0)

    def test_read_module_log(self):
        # Write some content to audit log
        logger_module.AUDIT_LOG_FILE.write_text("Line 1\nLine 2\nLine 3\n", encoding="utf-8")
        content = read_module_log("audit", max_lines=2)
        self.assertIn("Line 2", content)
        self.assertIn("Line 3", content)
        self.assertNotIn("Line 1", content)


if __name__ == "__main__":
    unittest.main()
