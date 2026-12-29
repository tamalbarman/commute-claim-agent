from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.mcp_server import (
    _parse_iso_date,
    tool_export_claim_package,
    tool_get_spend_summary,
    tool_list_claims,
)


class TestMcpServer(unittest.TestCase):
    def test_parse_iso_date_valid_and_invalid(self):
        self.assertIsNone(_parse_iso_date(None, "start_date"))
        self.assertIsNone(_parse_iso_date("  ", "start_date"))
        self.assertEqual(_parse_iso_date("2026-12-01", "start_date").isoformat(), "2026-12-01")
        with self.assertRaises(ValueError):
            _parse_iso_date("12/01/2026", "start_date")

    def test_refuses_public_mode(self):
        with patch.dict(os.environ, {"PUBLIC_MODE": "true"}):
            with self.assertRaises(RuntimeError):
                tool_list_claims()
            with self.assertRaises(RuntimeError):
                tool_get_spend_summary()
            with self.assertRaises(RuntimeError):
                tool_export_claim_package()

    def test_list_claims_and_validation(self):
        fake_result = {
            "claims": [{"id": "a", "provider": "Uber"}, {"id": "b", "provider": "Rapido"}],
            "summary": {"total_spend": 500.0, "claim_count": 2},
            "filters": {"start_date": "2026-12-01", "end_date": "2026-12-29"},
        }
        with patch.dict(os.environ, {"PUBLIC_MODE": "false"}), patch(
            "src.mcp_server.query_claims_and_analytics", return_value=fake_result
        ) as mock_query:
            res = tool_list_claims(
                start_date="2026-12-01",
                end_date="2026-12-29",
                category="commute",
                limit=1,
            )
            self.assertEqual(res["total_matched"], 2)
            self.assertEqual(res["returned"], 1)
            self.assertEqual(len(res["claims"]), 1)
            mock_query.assert_called_once()

            with self.assertRaises(ValueError):
                tool_list_claims(category="food")
            with self.assertRaises(ValueError):
                tool_list_claims(start_date="2026-12-29", end_date="2026-12-01")

    def test_get_spend_summary_shapes_response(self):
        fake_result = {
            "filters": {"start_date": "2026-01-01", "end_date": "2026-12-29"},
            "summary": {"total_spend": 1200.0, "gst_total": 180.0, "claim_count": 4},
            "charts": {
                "by_provider": [{"provider": "Uber", "amount": 1200.0}],
                "by_category": [{"category": "commute", "amount": 1200.0}],
                "by_route": [{"route": "Salt Lake → Airport", "count": 2, "amount": 1200.0}],
                "monthly": [{"month": "2026-12", "amount": 1200.0}],
            },
        }
        with patch.dict(os.environ, {"PUBLIC_MODE": "false"}), patch(
            "src.mcp_server.query_claims_and_analytics", return_value=fake_result
        ):
            res = tool_get_spend_summary()
            self.assertEqual(res["summary"]["total_spend"], 1200.0)
            self.assertEqual(res["by_provider"][0]["provider"], "Uber")
            self.assertEqual(res["top_routes"][0]["count"], 2)

    def test_export_claim_package_writes_to_workspace_exports(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            fake_workspace = {
                "data_dir": tmp_path,
                "claims_dir": tmp_path / "claims",
                "db_path": tmp_path / "claims.db",
            }
            with patch.dict(os.environ, {"PUBLIC_MODE": "false"}), patch(
                "src.mcp_server.get_workspace_paths", return_value=fake_workspace
            ), patch(
                "src.mcp_server.export_claim_package",
                return_value=(b"ZIPDATA", b"XLSXDATA", b"CSVDATA", 3),
            ):
                res = tool_export_claim_package(
                    format="csv",
                    start_date="2026-12-01",
                    end_date="2026-12-29",
                )
                out_file = Path(res["file_path"])
                self.assertEqual(res["format"], "csv")
                self.assertEqual(res["claim_count"], 3)
                self.assertTrue(out_file.exists())
                self.assertEqual(out_file.read_bytes(), b"CSVDATA")
                self.assertIn("exports", out_file.parts)

                with self.assertRaises(ValueError):
                    tool_export_claim_package(format="exe")


if __name__ == "__main__":
    unittest.main()
