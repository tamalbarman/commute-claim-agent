"""Smoke tests for the FastAPI backend & shared service module."""

from __future__ import annotations

import os
import unittest


class TestApiSmoke(unittest.TestCase):
    def test_fastapi_routes_registered(self) -> None:
        os.environ["PUBLIC_MODE"] = "true"
        from src.api import app

        paths = {route.path for route in app.routes}
        for required in (
            "/",
            "/api/health",
            "/api/config",
            "/api/auth/me",
            "/api/auth/login",
            "/api/auth/callback",
            "/api/auth/logout",
            "/api/claims",
            "/api/sync",
            "/api/upload",
            "/api/export/{fmt}",
        ):
            self.assertIn(required, paths, f"Missing route: {required}")


if __name__ == "__main__":
    unittest.main()
