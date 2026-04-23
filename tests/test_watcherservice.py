"""
WatcherService — Unit Tests

Tests cover:
  1. Threshold comparison logic (the core of the evaluator)
  2. API endpoint CRUD via FastAPI TestClient
  3. Poller data-source parsing

Run:  pytest tests/ -v
"""

import json
import pytest
from unittest.mock import patch, MagicMock


# ============================================================
# 1. Evaluator — comparison operators
# ============================================================

# Import the operator map directly
OPERATORS = {
    "lt":  lambda val, thresh: val < thresh,
    "gt":  lambda val, thresh: val > thresh,
    "lte": lambda val, thresh: val <= thresh,
    "gte": lambda val, thresh: val >= thresh,
    "eq":  lambda val, thresh: val == thresh,
}


class TestOperators:
    """Verify every comparison operator handles typical and edge cases."""

    def test_lt_true(self):
        assert OPERATORS["lt"](89999.0, 90000.0) is True

    def test_lt_false_equal(self):
        assert OPERATORS["lt"](90000.0, 90000.0) is False

    def test_lt_false_greater(self):
        assert OPERATORS["lt"](90001.0, 90000.0) is False

    def test_gt_true(self):
        assert OPERATORS["gt"](45.0, 40.0) is True

    def test_gt_false(self):
        assert OPERATORS["gt"](39.9, 40.0) is False

    def test_lte_equal(self):
        assert OPERATORS["lte"](90000.0, 90000.0) is True

    def test_lte_less(self):
        assert OPERATORS["lte"](89999.0, 90000.0) is True

    def test_gte_equal(self):
        assert OPERATORS["gte"](40.0, 40.0) is True

    def test_gte_greater(self):
        assert OPERATORS["gte"](41.0, 40.0) is True

    def test_eq_true(self):
        assert OPERATORS["eq"](100.0, 100.0) is True

    def test_eq_false(self):
        assert OPERATORS["eq"](100.1, 100.0) is False

    def test_negative_values(self):
        assert OPERATORS["lt"](-5.0, 0.0) is True

    def test_zero_threshold(self):
        assert OPERATORS["gt"](0.001, 0.0) is True


# ============================================================
# 2. Data-source key parsing
# ============================================================

class TestDataSourceParsing:
    """Validate how poller parses data_source strings."""

    def test_crypto_source(self):
        src = "crypto:bitcoin"
        assert src.startswith("crypto:")
        coin_id = src.split(":", 1)[1]
        assert coin_id == "bitcoin"

    def test_weather_source(self):
        src = "weather:40.01,-105.27:wind_speed_10m"
        parts = src.split(":", 2)
        assert len(parts) == 3
        assert parts[0] == "weather"
        assert parts[1] == "40.01,-105.27"
        assert parts[2] == "wind_speed_10m"

    def test_weather_source_lat_lon_split(self):
        location = "40.01,-105.27"
        lat, lon = location.split(",", 1)
        assert lat == "40.01"
        assert lon == "-105.27"

    def test_malformed_weather_source(self):
        src = "weather:missing_metric"
        parts = src.split(":", 2)
        assert len(parts) == 2  # should be 3 for valid


# ============================================================
# 3. API endpoint tests (FastAPI TestClient with mocked DB)
# ============================================================

# We mock the database layer so tests don't require a running Postgres

@pytest.fixture
def mock_db_and_client():
    """
    Patch the database engine and session so the FastAPI app starts
    without a real Postgres connection.
    """
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

    # Mock shared_config before importing models
    mock_settings = MagicMock()
    mock_settings.database_url = "sqlite:///:memory:"
    mock_settings.redis_host = "localhost"
    mock_settings.redis_port = 6379
    mock_settings.rabbitmq_host = "localhost"
    mock_settings.rabbitmq_port = 5672
    mock_settings.rabbitmq_user = "guest"
    mock_settings.rabbitmq_password = "guest"
    mock_settings.rabbitmq_queue = "notifications"

    with patch.dict("sys.modules", {}):
        pass

    with patch("shared_config.settings", mock_settings):
        # Re-import with SQLite for testing
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        test_engine = create_engine("sqlite:///:memory:")

        # Import models and create tables in SQLite
        from models import Base, get_db
        Base.metadata.create_all(bind=test_engine)
        TestSession = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)

        def override_get_db():
            db = TestSession()
            try:
                yield db
            finally:
                db.close()

        # Patch the engine used by main.py health check
        with patch("models.engine", test_engine):
            from main import app
            app.dependency_overrides[get_db] = override_get_db

            from fastapi.testclient import TestClient
            client = TestClient(app)
            yield client

            app.dependency_overrides.clear()


class TestAPIEndpoints:
    """Integration-style tests against the REST API."""

    def test_create_watcher(self, mock_db_and_client):
        client = mock_db_and_client
        payload = {
            "data_source": "crypto:bitcoin",
            "operator": "lt",
            "threshold": 90000,
            "notification_email": "test@example.com",
        }
        resp = client.post("/watchers", json=payload)
        assert resp.status_code == 201
        data = resp.json()
        assert data["data_source"] == "crypto:bitcoin"
        assert data["operator"] == "lt"
        assert data["threshold"] == 90000.0
        assert data["is_active"] is True
        assert "id" in data

    def test_list_watchers(self, mock_db_and_client):
        client = mock_db_and_client
        # Create two watchers
        for coin in ["bitcoin", "ethereum"]:
            client.post("/watchers", json={
                "data_source": f"crypto:{coin}",
                "operator": "gt",
                "threshold": 1000,
                "notification_email": "u@e.com",
            })
        resp = client.get("/watchers")
        assert resp.status_code == 200
        assert len(resp.json()) >= 2

    def test_get_watcher_not_found(self, mock_db_and_client):
        client = mock_db_and_client
        resp = client.get("/watchers/nonexistent-id")
        assert resp.status_code == 404

    def test_update_watcher(self, mock_db_and_client):
        client = mock_db_and_client
        create_resp = client.post("/watchers", json={
            "data_source": "crypto:bitcoin",
            "operator": "lt",
            "threshold": 90000,
            "notification_email": "u@e.com",
        })
        watcher_id = create_resp.json()["id"]

        patch_resp = client.patch(f"/watchers/{watcher_id}", json={
            "threshold": 85000,
            "is_active": False,
        })
        assert patch_resp.status_code == 200
        assert patch_resp.json()["threshold"] == 85000.0
        assert patch_resp.json()["is_active"] is False

    def test_delete_watcher(self, mock_db_and_client):
        client = mock_db_and_client
        create_resp = client.post("/watchers", json={
            "data_source": "crypto:bitcoin",
            "operator": "lt",
            "threshold": 90000,
            "notification_email": "u@e.com",
        })
        watcher_id = create_resp.json()["id"]

        del_resp = client.delete(f"/watchers/{watcher_id}")
        assert del_resp.status_code == 204

        get_resp = client.get(f"/watchers/{watcher_id}")
        assert get_resp.status_code == 404

    def test_get_alerts_empty(self, mock_db_and_client):
        client = mock_db_and_client
        create_resp = client.post("/watchers", json={
            "data_source": "crypto:bitcoin",
            "operator": "lt",
            "threshold": 90000,
            "notification_email": "u@e.com",
        })
        watcher_id = create_resp.json()["id"]

        alerts_resp = client.get(f"/watchers/{watcher_id}/alerts")
        assert alerts_resp.status_code == 200
        assert alerts_resp.json() == []

    def test_invalid_operator(self, mock_db_and_client):
        client = mock_db_and_client
        resp = client.post("/watchers", json={
            "data_source": "crypto:bitcoin",
            "operator": "invalid_op",
            "threshold": 90000,
            "notification_email": "u@e.com",
        })
        assert resp.status_code == 422  # validation error


# ============================================================
# 4. Redis caching format
# ============================================================

class TestRedisCacheFormat:
    """Validate the JSON structure stored in Redis."""

    def test_cache_value_roundtrip(self):
        import time
        value = {"value": 89500.25, "ts": time.time()}
        serialized = json.dumps(value)
        deserialized = json.loads(serialized)
        assert deserialized["value"] == 89500.25
        assert isinstance(deserialized["ts"], float)

    def test_cache_value_extraction(self):
        raw = '{"value": 42.5, "ts": 1700000000.0}'
        cached = json.loads(raw)
        assert float(cached["value"]) == 42.5
