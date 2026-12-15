"""Check the single-server dashboard and local configuration."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import config
import main
import agent
import memory_graph


@pytest.fixture(autouse=True)
def isolate_status(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_graph, "LOCAL_DB_FILE", str(tmp_path / "records.json"))
    monkeypatch.setattr(main, "_sessions", {})
    monkeypatch.setattr(agent, "EXTERNAL_AI", False)
    monkeypatch.setattr(agent, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(agent, "_last_ai_result", "untested")
    monkeypatch.setattr(agent.httpx, "post", lambda *a, **kw: pytest.fail("Unexpected provider call"))


def test_local_mode():
    with TestClient(main.app) as client:
        assert client.get("/").json()["app"] == "CatMoney"
        assert client.get("/openapi.json").json()["info"]["title"] == "CatMoney"
        assert client.get("/health").json() == {
            "app": "CatMoney", "storage": "empty", "ai": "disabled"
        }
        assert not Path(memory_graph.LOCAL_DB_FILE).exists()
        for text in [
            client.get("/patterns").json()["insights"],
            client.post("/chat", json={"question": "How much?"}).json()["answer"],
        ]:
            assert text.count("External AI is off") == 1
            assert "rate-limit" not in text


@pytest.mark.parametrize("raw", ["{", "{}", "[42]"])
def test_broken_storage_is_preserved(raw):
    db = Path(memory_graph.LOCAL_DB_FILE)
    db.write_text(raw)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        response = client.get("/health")
        assert response.status_code == 503
        assert response.json()["storage"] == "unreadable"
        assert not client.post("/goal", json={"goal_text": "Demo"}).is_success
        assert db.read_text() == raw
        db.write_text('[{"category":"goal"}]')
        assert client.get("/health").json()["storage"] == "readable"


@pytest.mark.parametrize("result,expected", [
    (("Example", None), "success"),
    ((None, "rate_limit"), "rate_limit"),
    ((None, "network_error"), "failed"),
])
def test_ai_status_tracks_real_requests_only(monkeypatch, result, expected):
    monkeypatch.setattr(agent, "EXTERNAL_AI", True)
    with TestClient(main.app) as client:
        assert client.get("/health").json()["ai"] == "missing_key"
        monkeypatch.setattr(agent, "OPENROUTER_API_KEY", "fake-test-key")
        assert client.get("/health").json()["ai"] == "untested"
        monkeypatch.setattr(agent, "_request_ai", lambda *args: result)
        answer = client.post("/chat", json={"question": "Hello"}).json()["answer"]
        assert ("rate-limit" in answer) == (expected == "rate_limit")
        assert client.get("/health").json()["ai"] == expected


def test_dashboard_and_api_share_server():
    with TestClient(main.app, base_url="http://testserver:18082") as client:
        page = client.get("/dashboard/")
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-cache"
        for path in ("app.js", "style.css", "import.js"):
            assert client.get(f"/dashboard/{path}").headers["cache-control"] == "no-cache"
        assert 'src="app.js"' in page.text
        for path in ("app.js", "import.js", "style.css", "assets/logo1.jpeg", "assets/money_bg.jpeg"):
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
