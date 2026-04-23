"""
WatcherService — FastAPI Ingestion API

Endpoints:
  POST   /watchers                     → Create a watcher rule
  GET    /watchers                     → List all watcher rules
  GET    /watchers/{watcher_id}        → Get a single watcher
  PATCH  /watchers/{watcher_id}        → Update a watcher
  DELETE /watchers/{watcher_id}        → Delete a watcher
  GET    /watchers/{watcher_id}/alerts → Alert history for a watcher
  GET    /health                       → Health check (Postgres, Redis, RabbitMQ)
"""

import sys
import os
import logging

# Ensure shared_config is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import asynccontextmanager
from typing import List

import redis
import pika
from fastapi import FastAPI, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import text

from models import Watcher, Alert, init_db, get_db, engine
from schemas import (
    WatcherCreate, WatcherUpdate, WatcherResponse,
    AlertResponse, HealthResponse,
)
from shared_config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("api")


# ---------- Lifespan ----------

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing database tables …")
    init_db()
    yield


app = FastAPI(
    title="WatcherService API",
    version="1.0.0",
    description="Monitoring-as-a-Service: define rules, get alerts.",
    lifespan=lifespan,
)


# ============================================================
# Watcher CRUD
# ============================================================

@app.post("/watchers", response_model=WatcherResponse, status_code=201)
def create_watcher(payload: WatcherCreate, db: Session = Depends(get_db)):
    """Register a new monitoring rule."""
    watcher = Watcher(
        data_source=payload.data_source,
        operator=payload.operator.value,
        threshold=payload.threshold,
        notification_email=payload.notification_email,
    )
    db.add(watcher)
    db.commit()
    db.refresh(watcher)
    logger.info("Created watcher %s for %s", watcher.id, watcher.data_source)
    return watcher


@app.get("/watchers", response_model=List[WatcherResponse])
def list_watchers(
    active_only: bool = Query(False, description="Filter to active watchers only"),
    db: Session = Depends(get_db),
):
    """List all watcher rules."""
    q = db.query(Watcher)
    if active_only:
        q = q.filter(Watcher.is_active == True)
    return q.order_by(Watcher.created_at.desc()).all()


@app.get("/watchers/{watcher_id}", response_model=WatcherResponse)
def get_watcher(watcher_id: str, db: Session = Depends(get_db)):
    """Get a single watcher by ID."""
    watcher = db.query(Watcher).filter(Watcher.id == watcher_id).first()
    if not watcher:
        raise HTTPException(status_code=404, detail="Watcher not found")
    return watcher


@app.patch("/watchers/{watcher_id}", response_model=WatcherResponse)
def update_watcher(watcher_id: str, payload: WatcherUpdate, db: Session = Depends(get_db)):
    """Partially update a watcher rule."""
    watcher = db.query(Watcher).filter(Watcher.id == watcher_id).first()
    if not watcher:
        raise HTTPException(status_code=404, detail="Watcher not found")
    update_data = payload.model_dump(exclude_unset=True)
    if "operator" in update_data and update_data["operator"] is not None:
        update_data["operator"] = update_data["operator"].value
    for field, value in update_data.items():
        setattr(watcher, field, value)
    db.commit()
    db.refresh(watcher)
    logger.info("Updated watcher %s", watcher.id)
    return watcher


@app.delete("/watchers/{watcher_id}", status_code=204)
def delete_watcher(watcher_id: str, db: Session = Depends(get_db)):
    """Delete a watcher and its alert history."""
    watcher = db.query(Watcher).filter(Watcher.id == watcher_id).first()
    if not watcher:
        raise HTTPException(status_code=404, detail="Watcher not found")
    db.delete(watcher)
    db.commit()
    logger.info("Deleted watcher %s", watcher_id)


# ============================================================
# Alert History
# ============================================================

@app.get("/watchers/{watcher_id}/alerts", response_model=List[AlertResponse])
def get_alerts(
    watcher_id: str,
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Retrieve alert history for a given watcher."""
    watcher = db.query(Watcher).filter(Watcher.id == watcher_id).first()
    if not watcher:
        raise HTTPException(status_code=404, detail="Watcher not found")
    alerts = (
        db.query(Alert)
        .filter(Alert.watcher_id == watcher_id)
        .order_by(Alert.created_at.desc())
        .limit(limit)
        .all()
    )
    return alerts


# ============================================================
# Health Check
# ============================================================

@app.get("/health", response_model=HealthResponse)
def health_check():
    """Verify connectivity to Postgres, Redis, and RabbitMQ."""
    status = {"postgres": "unknown", "redis": "unknown", "rabbitmq": "unknown"}

    # Postgres
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        status["postgres"] = "ok"
    except Exception as exc:
        status["postgres"] = f"error: {exc}"

    # Redis
    try:
        r = redis.Redis(host=settings.redis_host, port=settings.redis_port, socket_timeout=2)
        r.ping()
        status["redis"] = "ok"
    except Exception as exc:
        status["redis"] = f"error: {exc}"

    # RabbitMQ
    try:
        params = pika.ConnectionParameters(
            host=settings.rabbitmq_host,
            port=settings.rabbitmq_port,
            credentials=pika.PlainCredentials(settings.rabbitmq_user, settings.rabbitmq_password),
            connection_attempts=1,
            socket_timeout=2,
        )
        conn = pika.BlockingConnection(params)
        conn.close()
        status["rabbitmq"] = "ok"
    except Exception as exc:
        status["rabbitmq"] = f"error: {exc}"

    overall = "healthy" if all(v == "ok" for v in status.values()) else "degraded"
    return HealthResponse(status=overall, **status)


# ============================================================
# Entry point
# ============================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
