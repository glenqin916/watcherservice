"""
WatcherService — Data Poller Worker

Continuously fetches data from public APIs and caches the latest values in Redis.

Supported data sources:
  - CoinGecko API → crypto prices (key: "crypto:<coin_id>")
  - Open-Meteo API → weather metrics (key: "weather:<lat>,<lon>:<metric>")

The poller scans active watchers in PostgreSQL to determine which data sources
need to be polled, deduplicates them, fetches in bulk where possible, and
writes the results to Redis.
"""

import sys
import os
import time
import json
import logging
from typing import Dict, Set

import httpx
import redis
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from shared_config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] poller: %(message)s")
logger = logging.getLogger("poller")

# ---------- Database (read-only access to watchers) ----------

engine = create_engine(settings.database_url, pool_pre_ping=True)
Session = sessionmaker(bind=engine)

# ---------- Redis ----------

redis_client = redis.Redis(
    host=settings.redis_host,
    port=settings.redis_port,
    decode_responses=True,
)

# ---------- Constants ----------

COINGECKO_BASE = "https://api.coingecko.com/api/v3"
OPENMETA_BASE = "https://api.open-meteo.com/v1/forecast"

# Weather metrics we support (Open-Meteo current_weather and hourly params)
SUPPORTED_WEATHER_METRICS = {
    "temperature_2m",
    "wind_speed_10m",
    "relative_humidity_2m",
    "precipitation",
    "apparent_temperature",
    "wind_gusts_10m",
}


def get_active_data_sources() -> Set[str]:
    """Query PostgreSQL for distinct data sources from active watchers."""
    session = Session()
    try:
        from sqlalchemy import text
        rows = session.execute(
            text("SELECT DISTINCT data_source FROM watchers WHERE is_active = true")
        ).fetchall()
        return {row[0] for row in rows}
    except Exception as exc:
        logger.warning("Could not read watchers table (may not exist yet): %s", exc)
        return set()
    finally:
        session.close()


def fetch_crypto_prices(coin_ids: list[str]) -> Dict[str, float]:
    """
    Fetch current USD prices for a batch of coins via CoinGecko.
    Returns {coin_id: price}.
    """
    if not coin_ids:
        return {}
    ids_param = ",".join(coin_ids)
    url = f"{COINGECKO_BASE}/simple/price?ids={ids_param}&vs_currencies=usd"
    try:
        resp = httpx.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        results = {}
        for coin_id in coin_ids:
            if coin_id in data and "usd" in data[coin_id]:
                results[coin_id] = float(data[coin_id]["usd"])
        return results
    except Exception as exc:
        logger.error("CoinGecko request failed: %s", exc)
        return {}


def fetch_weather(lat: str, lon: str, metrics: list[str]) -> Dict[str, float]:
    """
    Fetch current weather data from Open-Meteo.
    Returns {metric: value}.
    """
    if not metrics:
        return {}
    # Open-Meteo provides current values via the 'current' parameter
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": ",".join(metrics),
    }
    try:
        resp = httpx.get(OPENMETA_BASE, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        current = data.get("current", {})
        results = {}
        for m in metrics:
            if m in current:
                results[m] = float(current[m])
        return results
    except Exception as exc:
        logger.error("Open-Meteo request failed: %s", exc)
        return {}


def poll_once():
    """Single polling cycle: discover sources → fetch → write Redis."""
    sources = get_active_data_sources()
    if not sources:
        logger.info("No active data sources to poll.")
        return

    # Partition sources
    crypto_coins: set[str] = set()
    weather_requests: Dict[str, set] = {}  # "(lat,lon)" → {metrics}

    for src in sources:
        if src.startswith("crypto:"):
            coin_id = src.split(":", 1)[1]
            crypto_coins.add(coin_id)
        elif src.startswith("weather:"):
            parts = src.split(":", 2)  # weather : lat,lon : metric
            if len(parts) == 3:
                location = parts[1]
                metric = parts[2]
                weather_requests.setdefault(location, set()).add(metric)
            else:
                logger.warning("Malformed weather source: %s", src)

    # ---- Fetch crypto ----
    if crypto_coins:
        prices = fetch_crypto_prices(list(crypto_coins))
        for coin_id, price in prices.items():
            key = f"crypto:{coin_id}"
            redis_client.set(key, json.dumps({"value": price, "ts": time.time()}))
            logger.info("Redis SET %s = %s", key, price)

    # ---- Fetch weather ----
    for location, metrics in weather_requests.items():
        lat, lon = location.split(",", 1)
        values = fetch_weather(lat.strip(), lon.strip(), list(metrics))
        for metric, value in values.items():
            key = f"weather:{location}:{metric}"
            redis_client.set(key, json.dumps({"value": value, "ts": time.time()}))
            logger.info("Redis SET %s = %s", key, value)


def main():
    logger.info("Poller starting — interval %ds", settings.poll_interval)
    while True:
        try:
            poll_once()
        except Exception as exc:
            logger.exception("Polling cycle failed: %s", exc)
        time.sleep(settings.poll_interval)


if __name__ == "__main__":
    main()
