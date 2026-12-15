"""Check the single-server dashboard and local configuration."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import config
import main


def test_dashboard_and_api_share_server():
    with TestClient(main.app, base_url="http://testserver:18082") as client:
        page = client.get("/dashboard/")
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-cache"
        for path in ("app.js", "style.css"):
            assert client.get(f"/dashboard/{path}").headers["cache-control"] == "no-cache"
        assert 'src="app.js"' in page.text
        for path in ("app.js", "style.css", "assets/logo1.jpeg", "assets/money_bg.jpeg"):
            client.get(f"/dashboard/{path}").raise_for_status()
        assert client.get("/health").is_success
        assert client.get("/dashboard/.env").status_code == 404
        assert client.get("/dashboard/package.json").status_code == 404


def test_port_override(monkeypatch):
    monkeypatch.delenv("CATMONEY_PORT", raising=False)
    assert config.server_port() == 8080
    monkeypatch.setenv("CATMONEY_PORT", "18082")
    assert config.server_port() == 18082


@pytest.mark.parametrize("value", ["invalid", "0", "65536"])
def test_invalid_port(monkeypatch, value):
    monkeypatch.setenv("CATMONEY_PORT", value)
    with pytest.raises(ValueError, match="CATMONEY_PORT"):
        config.server_port()
